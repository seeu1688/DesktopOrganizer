"""
合并 SyncDesktop 中名称相近的细碎分类目录。
用法: python merge_categories.py [--dry-run] [--target PATH]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

from organizer import (
    CONFIG_PATH,
    TOOL_DIR,
    _canonicalize_category,
    _category_parts,
    _entities_similar,
    _folder_file_count,
    _list_existing_categories,
    _normalize_entity,
    _pick_best_category,
    _prefixes_mergeable,
    _sanitize,
    load_config,
    log,
)


def _union_find_groups(categories: list[str]) -> list[list[str]]:
    n = len(categories)
    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    # canonicalize 后再做相似比较，让 "项目-DocMind v2.0" 与 "项目-DocMind" 也能合
    canon = [_canonicalize_category(name) for name in categories]
    for i in range(n):
        for j in range(i + 1, n):
            pi, si = _category_parts(canon[i])
            pj, sj = _category_parts(canon[j])
            if not _prefixes_mergeable(pi, pj):
                continue
            if _entities_similar(_normalize_entity(si), _normalize_entity(sj)):
                union(i, j)

    buckets: dict[int, list[str]] = {}
    for i, name in enumerate(categories):
        buckets.setdefault(find(i), []).append(name)

    return [sorted(v) for v in buckets.values() if len(v) > 1]


def _unique_dest_path(dest_dir: Path, filename: str) -> Path:
    dest = dest_dir / filename
    if not dest.exists():
        return dest
    stem = Path(filename).stem
    suffix = Path(filename).suffix
    n = 1
    while True:
        candidate = dest_dir / f"{stem}_{n}{suffix}"
        if not candidate.exists():
            return candidate
        n += 1


def _safe_source_tag(name: str) -> str:
    """合并冲突时用源目录名做去重后缀，比 _1/_2 保留更多语义。"""
    # 去掉前缀部分，保留实体；并清掉非法字符
    _, suffix = _category_parts(name)
    tag = (suffix or name).strip()
    tag = _sanitize(tag).replace(" ", "_")
    return tag or "src"


def merge_group(
    target_root: Path,
    group: list[str],
    keep: str,
    *,
    dry_run: bool,
) -> tuple[int, int]:
    """将 group 中除 keep 外的目录文件移入 keep。
    保留源目录的子层级；冲突文件用源类目名做去重后缀。
    返回 (移动文件数, 删除目录数)。
    """
    moved = 0
    removed = 0
    keep_dir = target_root / keep

    for name in group:
        if name == keep:
            continue
        src_dir = target_root / name
        if not src_dir.is_dir():
            continue

        files = sorted(p for p in src_dir.rglob("*") if p.is_file())
        if dry_run:
            log.info(f"[dry-run] 合并 | {name} -> {keep} | files={len(files)}")
            moved += len(files)
            removed += 1
            continue

        if files:
            keep_dir.mkdir(parents=True, exist_ok=True)

        src_tag = _safe_source_tag(name)
        for src in files:
            try:
                rel = src.relative_to(src_dir)
            except ValueError:
                rel = Path(src.name)
            dest_path = keep_dir / rel
            dest_path.parent.mkdir(parents=True, exist_ok=True)
            if dest_path.exists():
                # 冲突时附加源类目作为去重后缀: name__from_<src>.ext
                tagged = f"{rel.stem}__from_{src_tag}{rel.suffix}"
                dest_path = _unique_dest_path(dest_path.parent, tagged)
            try:
                shutil.move(str(src), str(dest_path))
                moved += 1
                log.info(f"已移动 | {rel} | {name} -> {keep}")
            except OSError as e:
                log.error(f"移动失败 | {src} -> {dest_path} | {e}")
                # 不抛出，继续处理后续文件，避免半完成状态

        # 清理源目录（包含可能残留的空子目录）；如果还有未移动的文件，不强删
        try:
            remaining = [p for p in src_dir.rglob("*") if p.is_file()]
            if remaining:
                log.warning(
                    f"源目录保留 | {name} | 仍有 {len(remaining)} 个文件未能移动"
                )
            else:
                shutil.rmtree(src_dir)
                removed += 1
                log.info(f"已删除空目录 | {name}")
        except OSError as e:
            log.warning(f"删除目录失败 | {name} | {e}")

    return moved, removed


def merge_categories(target_root: Path, *, dry_run: bool = False) -> dict:
    categories = _list_existing_categories(target_root)
    groups = _union_find_groups(categories)

    stats = {
        "groups": len(groups),
        "moved_files": 0,
        "removed_dirs": 0,
        "plans": [],
    }

    log.info("=" * 60)
    log.info(f"目录归并 | target={target_root} | groups={len(groups)} | dry_run={dry_run}")
    log.info("=" * 60)

    for group in sorted(groups, key=lambda g: g[0]):
        keep = _pick_best_category(group, target_root)
        plan = {"keep": keep, "merge": [g for g in group if g != keep]}
        stats["plans"].append(plan)
        log.info(f"归并组 | 保留={keep} | 合并={plan['merge']}")
        m, r = merge_group(target_root, group, keep, dry_run=dry_run)
        stats["moved_files"] += m
        stats["removed_dirs"] += r

    log.info("=" * 60)
    log.info(
        f"归并完成 | 组数={stats['groups']} | "
        f"移动文件={stats['moved_files']} | 删除目录={stats['removed_dirs']}"
    )
    log.info("=" * 60)
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge similar SyncDesktop category folders")
    parser.add_argument("--dry-run", action="store_true", help="仅预览，不实际移动")
    parser.add_argument("--target", help="归档根目录（默认读 config.json）")
    args = parser.parse_args()

    if args.target:
        target = Path(args.target)
    else:
        config = load_config()
        target = Path(config["target"])

    if not target.is_dir():
        log.error(f"目标目录不存在 | {target}")
        return 1

    merge_categories(target, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
