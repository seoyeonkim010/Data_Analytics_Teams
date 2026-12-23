from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    openai_api_key: str = ""
    openai_main_model: str = "gpt-6-sol"
    openai_analyst_model: str = "gpt-6-luna"
    data_root: Path = ROOT
    runtime_dir: Path = ROOT / "runtime"
    frontend_origin: str = "http://localhost:5173"
    agent_timeout_seconds: int = 600
    max_agent_turns: int = 30
    max_input_mb: int = 100
    enable_tracing: bool = False

    def model_post_init(self, __context):
        for name in ("data_root", "runtime_dir"):
            p = getattr(self, name).expanduser()
            object.__setattr__(self, name, (ROOT / p).resolve() if not p.is_absolute() else p.resolve())
