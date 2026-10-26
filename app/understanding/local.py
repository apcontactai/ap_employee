"""Fixed renderer/OCR subprocess, private derivatives and typed bounded results."""
import json
import os
import subprocess
import sys
import tempfile
from threading import Event,Lock
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from app.understanding.contract import Understanding, failure


class LocalSettings(BaseSettings):
    model_config=SettingsConfigDict(env_prefix='DOCUMENT_UNDERSTANDING_',extra='ignore',hide_input_in_errors=True)
    tesseract: str
    tessdata: str
    wsl_distribution: str | None = None
    wall_seconds: float = Field(default=120,ge=5,le=150)

    def command(self):
        # Executable/data paths are operator configuration; never document data.
        if self.wsl_distribution:
            if not self.tesseract.startswith('/') or not self.tessdata.startswith('/'):raise ValueError('OCR_CONFIGURATION')
        elif not Path(self.tesseract).is_absolute() or not Path(self.tessdata).is_absolute():raise ValueError('OCR_CONFIGURATION')
        return self.model_dump()


class ProviderCancelled(RuntimeError):
    """Process shutdown, never a provider observation or business failure."""


class LocalProvider:
    def __init__(self,settings:LocalSettings):
        self.settings=settings;settings.command();self._cancelled=Event();self._lock=Lock();self._process=None

    def cancel(self):
        self._cancelled.set()
        with self._lock:
            if self._process is not None and self._process.poll() is None:self._process.kill()

    def understand(self,source,*,content_type):
        if self._cancelled.is_set():raise ProviderCancelled
        data=source.read(20*1024*1024+1)
        if len(data)>20*1024*1024:return failure('RESOURCE_LIMIT',outcome='NEEDS_REVIEW')
        with tempfile.TemporaryDirectory(prefix='ap-understanding-') as directory:
            root=Path(directory);(root/'source').write_bytes(data)
            (root/'config.json').write_text(json.dumps(self.settings.command()),encoding='utf-8')
            env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','PATH')}
            env.update(PYTHONIOENCODING='utf-8',OMP_THREAD_LIMIT='1')
            try:
                with self._lock:
                    if self._cancelled.is_set():raise ProviderCancelled
                    process=subprocess.Popen([sys.executable,'-I','-B',str(Path(__file__).with_name('runner.py')),
                    str(root),content_type],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                    stdin=subprocess.DEVNULL)
                    self._process=process
                try:process.wait(timeout=self.settings.wall_seconds)
                finally:
                    if process.poll() is None:process.kill();process.wait()
                    with self._lock:self._process=None
                if self._cancelled.is_set():raise ProviderCancelled
                output=root/'result.json'
                if process.returncode or not output.exists():return failure('PROVIDER_ERROR')
                if output.stat().st_size>512*1024:return failure('PROVIDER_RESPONSE_INVALID')
                return Understanding.model_validate_json(output.read_bytes())
            except subprocess.TimeoutExpired:return failure('PROVIDER_TIMEOUT')
            except (OSError,ValueError):return failure('PROVIDER_RESPONSE_INVALID')
