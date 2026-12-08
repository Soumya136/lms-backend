import logging
import os
import uuid
from dataclasses import dataclass

from fastapi import HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.storage import storage
from app.domain.auth.models import User
from app.domain.courses.models import Course, Module, Lesson, LessonDocument
from app.domain.courses.schemas import CourseCreate, ModuleCreate, LessonCreate

logger = logging.getLogger(__name__)


# --- Courses / Modules / Lessons ---

async def create_course(db: AsyncSession, course_in: CourseCreate, instructor_id: int) -> Course:
    course = Course(**course_in.model_dump(), instructor_id=instructor_id)
    db.add(course)
    await db.commit()
    await db.refresh(course)
    return course


async def get_courses(db: AsyncSession, skip: int = 0, limit: int = 20) -> list[Course]:
    result = await db.execute(select(Course).offset(skip).limit(limit))
    return list(result.scalars().all())


async def get_course_detail(db: AsyncSession, course_id: int) -> Course | None:
    query = (
        select(Course)
        .where(Course.id == course_id)
        .options(
            selectinload(Course.modules)
            .selectinload(Module.lessons)
            .selectinload(Lesson.documents)
        )
    )
    result = await db.execute(query)
    return result.scalar_one_or_none()


async def create_module(db: AsyncSession, course_id: int, module_in: ModuleCreate) -> Module:
    module = Module(**module_in.model_dump(), course_id=course_id)
    db.add(module)
    await db.commit()
    await db.refresh(module)
    await db.refresh(module, attribute_names=["lessons"])
    return module


async def create_lesson(db: AsyncSession, module_id: int, lesson_in: LessonCreate) -> Lesson:
    lesson = Lesson(**lesson_in.model_dump(), module_id=module_id)
    db.add(lesson)
    await db.commit()
    await db.refresh(lesson)
    await db.refresh(lesson, attribute_names=["documents"])
    return lesson


# --- Ownership helpers ---

async def get_module_for_owner(db: AsyncSession, module_id: int, user: User) -> Module:
    """Return the module if it exists and the user is its course instructor (404 / 403 otherwise)."""
    result = await db.execute(
        select(Module).where(Module.id == module_id).options(selectinload(Module.course))
    )
    module = result.scalar_one_or_none()
    if not module:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Module not found")
    if module.course.instructor_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to modify this course")
    return module


async def get_lesson_for_owner(db: AsyncSession, lesson_id: int, user: User) -> Lesson:
    """Return the lesson if it exists and the user is its course instructor (404 / 403 otherwise)."""
    result = await db.execute(
        select(Lesson)
        .where(Lesson.id == lesson_id)
        .options(selectinload(Lesson.module).selectinload(Module.course))
    )
    lesson = result.scalar_one_or_none()
    if not lesson:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lesson not found")
    if lesson.module.course.instructor_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to modify this course")
    return lesson


async def get_document_for_owner(db: AsyncSession, document_id: int, user: User) -> LessonDocument:
    """Return the document if it exists and the user owns its course (404 / 403 otherwise)."""
    result = await db.execute(
        select(LessonDocument)
        .where(LessonDocument.id == document_id)
        .options(
            selectinload(LessonDocument.lesson)
            .selectinload(Lesson.module)
            .selectinload(Module.course)
        )
    )
    document = result.scalar_one_or_none()
    if not document:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    if document.lesson.module.course.instructor_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access this document")
    return document


# --- Lesson documents ---

ALLOWED_DOCUMENT_TYPES: dict[str, tuple[str, str]] = {
    # extension: (file_type, canonical mime type)
    ".pdf": ("pdf", "application/pdf"),
    ".docx": ("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"),
    ".md": ("md", "text/markdown"),
}

_READ_CHUNK_SIZE = 1024 * 1024  # 1 MiB


@dataclass
class ValidatedDocument:
    original_filename: str
    extension: str
    file_type: str
    mime_type: str
    data: bytes


async def validate_document(upload: UploadFile) -> ValidatedDocument:
    """Check extension, size and file signature; return the file bytes. Raises 400 / 413."""
    filename = os.path.basename(upload.filename or "").strip()
    if not filename:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="A file name is required.")

    extension = os.path.splitext(filename)[1].lower()
    if extension not in ALLOWED_DOCUMENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"'{filename}': unsupported file type. Allowed: {', '.join(ALLOWED_DOCUMENT_TYPES)}.",
        )
    file_type, mime_type = ALLOWED_DOCUMENT_TYPES[extension]

    max_bytes = settings.MAX_UPLOAD_SIZE * 1024 * 1024
    buffer = bytearray()
    while chunk := await upload.read(_READ_CHUNK_SIZE):
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"'{filename}' exceeds the {settings.MAX_UPLOAD_SIZE} MB limit.",
            )
    data = bytes(buffer)

    if not data:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"'{filename}' is empty.")

    # Verify the content really matches the extension
    if file_type == "pdf" and not data.startswith(b"%PDF"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"'{filename}' is not a valid PDF file.")
    if file_type == "docx" and not data.startswith(b"PK\x03\x04"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"'{filename}' is not a valid DOCX file.")
    if file_type == "md":
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail=f"'{filename}' is not a UTF-8 text/Markdown file."
            )

    return ValidatedDocument(
        original_filename=filename[:255],
        extension=extension,
        file_type=file_type,
        mime_type=mime_type,
        data=data,
    )


async def add_lesson_documents(
    db: AsyncSession, lesson: Lesson, files: list[UploadFile], user: User
) -> list[LessonDocument]:
    """Validate all files, upload them to storage and record them with status 'pending'.

    All-or-nothing: one invalid file rejects the whole request, and if anything fails
    after uploading, the already-uploaded objects are removed again.
    """
    if not files:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="At least one file is required.")

    validated = [await validate_document(f) for f in files]

    course_id = lesson.module.course_id
    uploaded_paths: list[str] = []
    documents: list[LessonDocument] = []
    try:
        for doc in validated:
            path = f"courses/{course_id}/lessons/{lesson.id}/{uuid.uuid4().hex}{doc.extension}"
            await storage.upload(path, doc.data, doc.mime_type)
            uploaded_paths.append(path)
            documents.append(
                LessonDocument(
                    lesson_id=lesson.id,
                    uploaded_by=user.id,
                    original_filename=doc.original_filename,
                    file_type=doc.file_type,
                    mime_type=doc.mime_type,
                    size_bytes=len(doc.data),
                    storage_path=path,
                    status="pending",
                )
            )
        db.add_all(documents)
        await db.commit()
    except Exception:
        await db.rollback()
        if uploaded_paths:
            try:
                await storage.delete(uploaded_paths)
            except Exception:
                logger.exception("Failed to clean up uploaded objects: %s", uploaded_paths)
        raise

    for document in documents:
        await db.refresh(document)
    return documents


async def list_lesson_documents(db: AsyncSession, lesson_id: int) -> list[LessonDocument]:
    result = await db.execute(
        select(LessonDocument).where(LessonDocument.lesson_id == lesson_id).order_by(LessonDocument.id)
    )
    return list(result.scalars().all())


async def delete_lesson_document(db: AsyncSession, document: LessonDocument) -> None:
    await storage.delete([document.storage_path])
    await db.delete(document)
    await db.commit()
