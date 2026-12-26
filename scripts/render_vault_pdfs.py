"""Render PDFs for all Quarto vaults and place them in each vault's root directory."""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
from pathlib import Path

import yaml
from loguru import logger

REPO_ROOT = Path(__file__).resolve().parents[1]
VAULTS_DIR = REPO_ROOT / "docs" / "vaults"
SITE_DIR = REPO_ROOT / "reports" / "site"

FRONTMATTER_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---(?:\s*\r?\n|\Z)", re.DOTALL)
OUTPUT_CREATED_RE = re.compile(r"Output created:\s*(.+)")


def parse_pdf_output_name(qmd_path: Path) -> str:
    """Return format.pdf.output-file from YAML frontmatter, or <stem>.pdf."""
    text = qmd_path.read_text(encoding="utf-8", errors="replace")
    match = FRONTMATTER_RE.match(text)
    if match:
        try:
            data = yaml.safe_load(match.group(1))
            if isinstance(data, dict):
                fmt = data.get("format")
                if isinstance(fmt, dict):
                    pdf_cfg = fmt.get("pdf")
                    if isinstance(pdf_cfg, dict):
                        out_file = pdf_cfg.get("output-file")
                        if isinstance(out_file, str) and out_file.strip():
                            return out_file.strip()
        except yaml.YAMLError as exc:
            logger.warning(f"Could not parse YAML frontmatter in {qmd_path}: {exc}")
    return f"{qmd_path.stem}.pdf"


def discover_targets(vault_filter: str | None = None) -> list[tuple[Path, Path]]:
    """Discover (vault_dir, qmd_path) rendering targets across docs/vaults."""
    targets: list[tuple[Path, Path]] = []
    for vault_dir in sorted(VAULTS_DIR.iterdir()):
        if not vault_dir.is_dir() or vault_dir.name.startswith("."):
            continue
        if vault_filter and vault_dir.name != vault_filter:
            continue

        index_qmd = vault_dir / "index.qmd"
        if index_qmd.is_file() and index_qmd.read_text(encoding="utf-8", errors="replace").strip():
            targets.append((vault_dir, index_qmd))
        elif (vault_dir / "readings").is_dir():
            for reading_qmd in sorted((vault_dir / "readings").glob("*.qmd")):
                targets.append((vault_dir, reading_qmd))

        tarea_qmd = vault_dir / "tarea" / "index.qmd"
        if tarea_qmd.is_file():
            targets.append((vault_dir, tarea_qmd))

    return targets


def locate_output_pdf(
    qmd_rel: Path, pdf_name: str, combined_output: str
) -> Path | None:
    """Locate the PDF produced by Quarto."""
    site_candidate = SITE_DIR / qmd_rel.parent / pdf_name
    if site_candidate.is_file():
        return site_candidate

    local_candidate = REPO_ROOT / qmd_rel.parent / pdf_name
    if local_candidate.is_file():
        return local_candidate

    for line in reversed(combined_output.splitlines()):
        match = OUTPUT_CREATED_RE.search(line)
        if match:
            raw_path = match.group(1).strip()
            candidate = Path(raw_path)
            if not candidate.is_absolute():
                candidate = (REPO_ROOT / candidate).resolve()
            if candidate.is_file():
                return candidate
            alt = (REPO_ROOT / qmd_rel.parent / raw_path).resolve()
            if alt.is_file():
                return alt

    return None


def render_target(vault_dir: Path, qmd_path: Path) -> tuple[bool, str]:
    """Render a single QMD file to PDF and move it to vault_dir."""
    qmd_rel = qmd_path.relative_to(REPO_ROOT)
    pdf_name = parse_pdf_output_name(qmd_path)
    dest_pdf = vault_dir / pdf_name

    logger.info(f"Rendering {qmd_rel.as_posix()} -> {dest_pdf.relative_to(REPO_ROOT).as_posix()}")
    proc = subprocess.run(
        ["quarto", "render", qmd_rel.as_posix(), "--to", "pdf"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )

    combined = f"{proc.stdout}\n{proc.stderr}"
    if proc.returncode != 0:
        tail = "\n".join(combined.strip().splitlines()[-25:])
        logger.error(f"FAILED {qmd_rel.as_posix()} (exit {proc.returncode}):\n{tail}")
        return False, f"exit {proc.returncode}"

    produced = locate_output_pdf(qmd_rel, pdf_name, combined)
    if produced is None:
        logger.error(f"FAILED {qmd_rel.as_posix()}: output PDF not found ({pdf_name})")
        return False, "output PDF not found"

    if produced.resolve() != dest_pdf.resolve():
        dest_pdf.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(produced), str(dest_pdf))

    size_kb = dest_pdf.stat().st_size / 1024
    logger.info(
        f"OK {dest_pdf.relative_to(REPO_ROOT).as_posix()} ({size_kb:.1f} KB)"
    )
    return True, f"{size_kb:.1f} KB"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Render PDFs for all Quarto vaults into each vault's root directory."
    )
    parser.add_argument(
        "--vault",
        default=None,
        help="Optional vault directory name to render only that vault.",
    )
    args = parser.parse_args()

    targets = discover_targets(vault_filter=args.vault)
    if not targets:
        logger.warning("No rendering targets found.")
        return 1

    logger.info(f"Discovered {len(targets)} PDF target(s).")
    succeeded: list[str] = []
    failed: list[str] = []

    for vault_dir, qmd_path in targets:
        rel_str = qmd_path.relative_to(REPO_ROOT).as_posix()
        ok, detail = render_target(vault_dir, qmd_path)
        if ok:
            succeeded.append(f"{rel_str} ({detail})")
        else:
            failed.append(f"{rel_str} ({detail})")

    logger.info(f"Summary: {len(succeeded)} succeeded, {len(failed)} failed.")
    for item in succeeded:
        logger.info(f"  [OK] {item}")
    for item in failed:
        logger.error(f"  [FAIL] {item}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
