from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.courses.models import Course, Module, Lesson
from app.domain.courses.schemas import CourseCreate, ModuleCreate, LessonCreate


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
        .options(selectinload(Course.modules).selectinload(Module.lessons))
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
    return lesson