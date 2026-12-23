import hashlib
import json
import shutil
from pathlib import Path
from .config import ROOT, Settings

ALLOWED = {".csv", ".tsv", ".json", ".jsonl", ".parquet", ".xlsx", ".xls", ".txt", ".md", ".pdf", ".png", ".jpg", ".jpeg", ".yaml", ".yml", ".sql"}


def skill_catalog():
    items = []
    for path in sorted((ROOT / "skills").glob("*/SKILL.md")):
        lines = path.read_text().splitlines()
        description = next((line.removeprefix("description:").strip() for line in lines if line.startswith("description:")), "")
        items.append({"id": path.parent.name, "description": description})
    return items


def source_folder(settings: Settings, folder: str):
    source = Path(folder).expanduser()
    if not source.is_absolute():
        source = settings.data_root / source
    source = source.resolve()
    if not source.is_relative_to(settings.data_root):
        raise ValueError("Data folder must be inside DATA_ROOT configured in .env")
    if source == settings.runtime_dir or source.is_relative_to(settings.runtime_dir):
        raise ValueError("Use a source data folder outside the app runtime directory")
    if not source.is_dir():
        raise ValueError("Data folder does not exist")
    return source


def snapshot(settings: Settings, run_id: str, request: dict):
    """Freeze bounded inputs. No hidden files, symlinks, executables, or credentials."""
    run_dir = settings.runtime_dir / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    index_file = run_dir / "inventory.json"
    if index_file.exists():
        return json.loads(index_file.read_text())
    source = source_folder(settings, request["data_folder"])
    destination = run_dir / "input"
    if destination.exists():
        shutil.rmtree(destination)
    destination.mkdir()
    total, inventory = 0, []
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if any(part.startswith(".") for part in relative.parts) or path.is_symlink():
            continue
        if any(parent.is_symlink() for parent in path.parents if parent != source.parent):
            continue
        if not path.is_file() or path.suffix.lower() not in ALLOWED:
            continue
        if path.resolve().is_relative_to(settings.runtime_dir):
            continue
        size = path.stat().st_size
        total += size
        if total > settings.max_input_mb * 1024 * 1024 or len(inventory) >= 1000:
            raise ValueError(f"Input exceeds {settings.max_input_mb} MB or 1,000 files")
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        digest = hashlib.sha256(target.read_bytes()).hexdigest()
        inventory.append({"path": str(relative), "bytes": size, "sha256": digest})
    if not inventory:
        raise ValueError("No supported data files found in this folder")
    skill_destination = run_dir / "skills"
    if skill_destination.exists():
        shutil.rmtree(skill_destination)
    skill_destination.mkdir()
    available = {item["id"] for item in skill_catalog()}
    for name in request["skills"]:
        if name not in available:
            raise ValueError(f"Unknown skill: {name}")
        shutil.copytree(ROOT / "skills" / name, skill_destination / name)
    # Save last: presence marks a completely materialized input/skill snapshot.
    temporary = run_dir / "inventory.tmp"
    temporary.write_text(json.dumps(inventory, indent=2))
    temporary.replace(index_file)
    return inventory


def safe_file(root: Path, relative: str):
    part_path = Path(relative)
    if part_path.is_absolute() or ".." in part_path.parts or root.is_symlink():
        raise ValueError("Artifact not found")
    current = root
    for part in part_path.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Artifact not found")
    candidate = root / relative
    if candidate.is_symlink() or not candidate.resolve().is_relative_to(root.resolve()) or not candidate.is_file():
        raise ValueError("Artifact not found")
    return candidate
