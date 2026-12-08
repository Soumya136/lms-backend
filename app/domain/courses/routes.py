from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.storage import storage
from app.domain.auth.dependencies import get_current_user
from app.domain.auth.models import User
from app.domain.courses import service
from app.domain.courses.models import Course
from app.domain.courses.schemas import (
    CourseCreate,
    CourseResponse,
    CourseDetailResponse,
    ModuleCreate,
    ModuleResponse,
    LessonCreate,
    LessonResponse,
    LessonDocumentResponse,
    DocumentDownloadResponse,
)

SIGNED_URL_EXPIRES_IN = 3600  # seconds

router = APIRouter(prefix="/courses", tags=["Courses"])


@router.post("/", response_model=CourseResponse, status_code=status.HTTP_201_CREATED)
async def create_course(
    course_in: CourseCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    return await service.create_course(db, course_in, instructor_id=current_user.id)


@router.get("/", response_model=list[CourseResponse])
async def list_courses(skip: int = 0, limit: int = 20, db: AsyncSession = Depends(get_db)):
    return await service.get_courses(db, skip=skip, limit=limit)


@router.get("/{course_id}", response_model=CourseDetailResponse)
async def get_course(course_id: int, db: AsyncSession = Depends(get_db)):
    course = await service.get_course_detail(db, course_id)
    if not course:
        raise HTTPException(status_code=404, detail="Course not found")
    return course


@router.post("/{course_id}/modules", response_model=ModuleResponse, status_code=status.HTTP_201_CREATED)
async def add_module(
    course_id: int,
    module_in: ModuleCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    course = await db.get(Course, course_id)
    if not course:
        raise HTTPException(status_code=404, detail="Course not found")
    if course.instructor_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to modify this course")
    
    return await service.create_module(db, course_id, module_in)


@router.post("/modules/{module_id}/lessons", response_model=LessonResponse, status_code=status.HTTP_201_CREATED)
async def add_lesson(
    module_id: int,
    lesson_in: LessonCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await service.get_module_for_owner(db, module_id, current_user)
    return await service.create_lesson(db, module_id, lesson_in)


# --- Lesson documents (PDF / DOCX / MD) ---

@router.post(
    "/lessons/{lesson_id}/documents",
    response_model=list[LessonDocumentResponse],
    status_code=status.HTTP_201_CREATED,
    summary="Upload source documents (PDF, DOCX, MD) to a lesson",
)
async def upload_lesson_documents(
    lesson_id: int,
    files: list[UploadFile] = File(..., description="One or more .pdf, .docx or .md files"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Store the files and register them with status `pending` for later parsing / question generation."""
    lesson = await service.get_lesson_for_owner(db, lesson_id, current_user)
    return await service.add_lesson_documents(db, lesson, files, current_user)


@router.get(
    "/lessons/{lesson_id}/documents",
    response_model=list[LessonDocumentResponse],
    summary="List a lesson's documents",
)
async def list_lesson_documents(
    lesson_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    await service.get_lesson_for_owner(db, lesson_id, current_user)
    return await service.list_lesson_documents(db, lesson_id)


@router.get(
    "/documents/{document_id}/download-url",
    response_model=DocumentDownloadResponse,
    summary="Get a short-lived signed download URL for a document",
)
async def get_document_download_url(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    document = await service.get_document_for_owner(db, document_id, current_user)
    url = await storage.create_signed_url(document.storage_path, expires_in=SIGNED_URL_EXPIRES_IN)
    return DocumentDownloadResponse(url=url, expires_in=SIGNED_URL_EXPIRES_IN)


@router.delete(
    "/documents/{document_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a lesson document",
)
async def delete_document(
    document_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    document = await service.get_document_for_owner(db, document_id, current_user)
    await service.delete_lesson_document(db, document)
    return Response(status_code=status.HTTP_204_NO_CONTENT)