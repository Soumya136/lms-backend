from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    PROJECT_NAME: str = "AI-LMS API"
    API_V1_STR: str = "/api/v1"
    
    # Database configurations
    POSTGRES_SERVER: str = "localhost"
    POSTGRES_USER: str = "lms_user"
    POSTGRES_PASSWORD: str = "lms_password"
    POSTGRES_DB: str = "lms_db"
    POSTGRES_PORT: str = "5432"
    
    # Construct the async connection string
    @property
    def ASYNC_DATABASE_URI(self) -> str:
        return f"postgresql+asyncpg://{self.POSTGRES_USER}:{self.POSTGRES_PASSWORD}@{self.POSTGRES_SERVER}:{self.POSTGRES_PORT}/{self.POSTGRES_DB}"
        
    # Security
    SECRET_KEY: str = "YOUR_SUPER_SECRET_KEY_CHANGE_THIS_IN_PRODUCTION"
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    
    # Redis / Celery
    REDIS_URI: str = "redis://localhost:6379/0"

    # Supabase Storage (lesson documents)
    SUPABASE_URL: str = ""
    SUPABASE_SERVICE_ROLE_KEY: str = ""
    SUPABASE_STORAGE_BUCKET: str = "lesson-documents"
    MAX_UPLOAD_SIZE: int = 20  # MB

    class Config:
        case_sensitive = True
        env_file = ".env"

settings = Settings()
