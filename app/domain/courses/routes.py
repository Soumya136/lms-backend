from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.domain.auth.dependencies import get_current_user
from app.domain.auth.models import User
from app.domain.courses import service
from app.domain.courses.models import Course, Module
from app.domain.courses.schemas import (
    CourseCreate,
    CourseResponse,
    CourseDetailResponse,
    ModuleCreate,
    ModuleResponse,
    LessonCreate,
    LessonResponse,
)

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
    result = await db.execute(select(Module).where(Module.id == module_id))
    module = result.scalar_one_or_none()
    if not module:
        raise HTTPException(status_code=404, detail="Module not found")
    
    course = await db.get(Course, module.course_id)
    if course.instructor_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to modify this course")

    return await service.create_lesson(db, module_id, lesson_in)