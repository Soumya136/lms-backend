from datetime import datetime
from pydantic import BaseModel, ConfigDict


# --- Lesson Schemas ---
class LessonCreate(BaseModel):
    title: str
    content: str | None = None
    video_url: str | None = None
    order: int = 1


class LessonResponse(LessonCreate):
    id: int
    module_id: int

    model_config = ConfigDict(from_attributes=True)


# --- Module Schemas ---
class ModuleCreate(BaseModel):
    title: str
    order: int = 1


class ModuleResponse(ModuleCreate):
    id: int
    course_id: int
    lessons: list[LessonResponse] = []

    model_config = ConfigDict(from_attributes=True)


# --- Course Schemas ---
class CourseCreate(BaseModel):
    title: str
    description: str | None = None
    is_published: bool = False


class CourseResponse(CourseCreate):
    id: int
    instructor_id: int
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CourseDetailResponse(CourseResponse):
    modules: list[ModuleResponse] = []