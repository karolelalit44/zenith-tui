from __future__ import annotations

import importlib
import logging
from pathlib import Path
from typing import Any

from server.providers.token_counter import TokenCounter
from server.workspace.ignore import get_matcher

logger = logging.getLogger(__name__)

TREE_SITTER_EXTENSIONS = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".rb": "ruby",
    ".c": "c",
    ".cpp": "cpp",
    ".h": "c",
}
_TS_LANGUAGE_LOADERS: dict[str, tuple[str, str]] = {
    "python": ("tree_sitter_python", "language"),
    "javascript": ("tree_sitter_javascript", "language"),
    "typescript": ("tree_sitter_typescript", "language_typescript"),
    "typescript_tsx": ("tree_sitter_typescript", "language_tsx"),
    "go": ("tree_sitter_go", "language"),
    "rust": ("tree_sitter_rust", "language"),
    "java": ("tree_sitter_java", "language"),
    "ruby": ("tree_sitter_ruby", "language"),
    "c": ("tree_sitter_c", "language"),
    "cpp": ("tree_sitter_c", "language"),
}
DEFINITION_QUERIES: dict[str, str] = {
    "python": "(function_definition name: (identifier) @name) @def (class_definition name: (identifier) @name) @def",
    "javascript": "(function_declaration name: (identifier) @name) @def (class_declaration name: (identifier) @name) @def (lexical_declaration (variable_declarator name: (identifier) @name)) @def",
    "typescript": "(function_signature name: (identifier) @name) @def (class_declaration name: (type_identifier) @name) @def (interface_declaration name: (type_identifier) @name) @def (type_alias_declaration name: (type_identifier) @name) @def (lexical_declaration (variable_declarator name: (identifier) @name)) @def",
    "go": "(function_declaration name: (identifier) @name) @def (type_declaration (type_spec name: (type_identifier) @name)) @def",
    "rust": "(function_item name: (identifier) @name) @def (struct_item name: (type_identifier) @name) @def (enum_item name: (type_identifier) @name) @def (impl_item name: (type_identifier) @name) @def (trait_item name: (type_identifier) @name) @def",
    "java": "(method_declaration name: (identifier) @name) @def\n(class_declaration name: (identifier) @name) @def\n(interface_declaration name: (identifier) @name) @def",
    "ruby": "(method name: (identifier) @name) @def\n(class name: (constant) @name) @def\n(module name: (constant) @name) @def",
    "c": "(function_declarator declarator: (identifier) @name) @def\n(type_definition (type_identifier) @name) @def\n(struct_specifier name: (type_identifier) @name) @def",
    "cpp": "(function_declarator declarator: (identifier) @name) @def\n(class_specifier name: (type_identifier) @name) @def\n(struct_specifier name: (type_identifier) @name) @def",
}


class RepoMap:
    def __init__(self, workspace_root: str | Path) -> None:
        self.root = Path(workspace_root).resolve()
        self._symbol_cache: dict[str, dict[str, Any]] = {}
        self._language_cache: dict[str, Any] = {}
        self._file_cache: list[Path] | None = None
        self._token_counter = TokenCounter()
        self._matcher = get_matcher(workspace_root)

    def _get_git_files(self) -> list[str] | None:
        from server.workspace.git import GitOps

        self._matcher.refresh()
        git = GitOps(str(self.root))
        if not git.is_git_repo():
            return None
        files: set[str] = set()
        code, stdout, _ = git._run("ls-files")
        if code == 0:
            files.update(line.strip() for line in stdout.splitlines() if line.strip())
        code, stdout, _ = git._run("status", "--porcelain", "--untracked-files=all")
        if code == 0:
            for line in stdout.splitlines():
                line = line.rstrip("\n")
                if len(line) >= 4 and line[:2] == "??":
                    rel = line[3:]
                    if not self._matcher.is_ignored(rel):
                        files.add(rel)
        result: list[str] = []
        for rel in files:
            candidate = (self.root / rel).resolve()
            try:
                rel_posix = candidate.relative_to(self.root).as_posix()
            except ValueError:
                continue
            if candidate.is_file():
                result.append(rel_posix)
        return sorted(result)

    def _list_files(self) -> list[Path]:
        self._matcher.refresh()
        git_files = self._get_git_files()
        if git_files is not None:
            return [self.root / f for f in git_files]
        return [
            f
            for f in self.root.rglob("*")
            if f.is_file() and not self._matcher.is_ignored(f.relative_to(self.root))
        ]

    def _iter_files(self) -> list[Path]:
        if self._file_cache is None:
            self._file_cache = self._list_files()
        return self._file_cache

    def _get_language(self, lang_name: str) -> Any | None:
        if lang_name in self._language_cache:
            return self._language_cache[lang_name]
        spec = _TS_LANGUAGE_LOADERS.get(lang_name)
        if spec is None:
            self._language_cache[lang_name] = None
            return None
        module_name, fn_name = spec
        try:
            from tree_sitter import Language as TSLanguage

            mod = importlib.import_module(module_name)
            lang_obj = TSLanguage(getattr(mod, fn_name)())
        except ImportError:
            logger.debug("Tree-sitter language not available: %s", lang_name)
            lang_obj = None
        self._language_cache[lang_name] = lang_obj
        return lang_obj

    def _extract_symbols(self, file_path: Path) -> list[dict[str, Any]]:
        cache_key = str(file_path)
        try:
            mtime = file_path.stat().st_mtime_ns
        except OSError:
            mtime = 0
        cached = self._symbol_cache.get(cache_key)
        if cached is not None and cached.get("mtime") == mtime:
            return cached["symbols"]
        symbols: list[dict[str, Any]] = []
        lang_name = TREE_SITTER_EXTENSIONS.get(file_path.suffix.lower())
        if lang_name:
            lang = self._get_language(lang_name)
            query_scm = DEFINITION_QUERIES.get(lang_name)
            if lang is not None and query_scm:
                try:
                    source_bytes = file_path.read_text(
                        encoding="utf-8", errors="replace"
                    ).encode("utf-8")
                    from tree_sitter import Parser, Query, QueryCursor

                    tree = Parser(lang).parse(source_bytes)
                    query = Query(lang, query_scm)
                    captures: dict[str, list[Any]] = {}
                    if hasattr(query, "captures"):
                        captures = query.captures(tree.root_node)
                    else:
                        for _, groups in QueryCursor(query).matches(tree.root_node):
                            for cap_name, nodes in groups.items():
                                captures.setdefault(cap_name, []).extend(nodes)
                    seen_names: set[str] = set()
                    for capture_name, nodes in captures.items():
                        if not (capture_name == "name" or capture_name.startswith("name.")):
                            continue
                        for node in nodes:
                            if node.text is None:
                                continue
                            name = node.text.decode("utf-8", errors="replace")
                            if name not in seen_names:
                                seen_names.add(name)
                                symbols.append({"name": name, "line": node.start_point[0]})
                except Exception as e:
                    logger.debug("Failed to extract symbols from %s: %s", file_path, e)
        self._symbol_cache[cache_key] = {"mtime": mtime, "symbols": symbols}
        return symbols

    def _rank_files(self, all_files: list[Path]) -> list[str]:
        if not all_files:
            return []
        scored = [
            (
                file_path.relative_to(self.root).as_posix(),
                1.0 + len(self._extract_symbols(file_path)) * 2.0,
            )
            for file_path in all_files
        ]
        scored.sort(key=lambda item: -item[1])
        return [rel for rel, _ in scored]

    def get_structure(self, max_depth: int = 3) -> dict[str, Any]:
        structure: dict[str, Any] = {"name": self.root.name, "type": "directory", "children": []}
        self._matcher.refresh()
        self._scan(self.root, structure["children"], 0, max_depth)
        return structure

    def _scan(self, path: Path, children: list[dict[str, Any]], depth: int, max_depth: int) -> None:
        if depth >= max_depth:
            return
        try:
            items = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except PermissionError:
            return
        for item in items:
            try:
                rel = item.relative_to(self.root)
            except ValueError:
                continue
            if item.is_dir():
                if self._matcher.is_ignored_dir(rel):
                    continue
                node: dict[str, Any] = {"name": item.name, "type": "directory", "children": []}
                self._scan(item, node["children"], depth + 1, max_depth)
                if not node["children"] and depth + 1 < max_depth:
                    continue
            else:
                if self._matcher.is_ignored(rel):
                    continue
                try:
                    size = item.stat().st_size
                except OSError:
                    size = 0
                node = {"name": item.name, "type": "file", "size": size}
            children.append(node)

    def _count_tokens(self, text: str) -> int:
        return self._token_counter.count(text, "cl100k_base")

    def _build_symbol_blocks(self, ranked_files: list[str]) -> list[tuple[str, str]]:
        blocks: list[tuple[str, str]] = []
        for rel_path in ranked_files:
            defs = self._extract_symbols(self.root / rel_path)
            if defs:
                def_names = [
                    f"  {d['name'][:97] + '...' if len(d['name']) > 100 else d['name']} (line {d['line']})"
                    for d in defs[:10]
                ]
                blocks.append((rel_path, f"\n{rel_path}:\n" + "\n".join(def_names)))
        return blocks

    def _fit_blocks_to_budget(
        self, blocks: list[tuple[str, str]], base_text: str, max_tokens: int
    ) -> list[tuple[str, str]]:
        header = "Key Definitions:"
        lo, hi, best = 0, len(blocks), 0
        while lo <= hi:
            mid = (lo + hi) // 2
            symbols_text = "".join(b[1] for b in blocks[:mid])
            if self._count_tokens(f"{base_text}\n\n{header}{symbols_text}") <= max_tokens:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        return blocks[:best]

    def _format_tree(self, node: dict[str, Any], prefix: str = "", is_last: bool = True) -> str:
        connector = "" if prefix == "" else ("└── " if is_last else "├── ")
        suffix = "/" if node["type"] == "directory" else ""
        lines = [f"{prefix}{connector}{node['name']}{suffix}"]
        children = node.get("children", [])
        child_prefix = prefix + ("" if prefix == "" else ("    " if is_last else "│   "))
        for i, child in enumerate(children):
            lines.append(self._format_tree(child, child_prefix, i == len(children) - 1))
        return "\n".join(lines)

    def get_file_count(self) -> int:
        return len(self._iter_files())

    def iter_tracked_files(self) -> list[Path]:
        return self._iter_files()

    def invalidate(self) -> None:
        self._file_cache = None
        self._symbol_cache.clear()

    def get_repo_map(self, max_tokens: int = 1024) -> str:
        all_files = self._iter_files()
        if not all_files:
            return ""
        base_text = f"Directory Structure:\n{self._format_tree(self.get_structure())}"
        if self._count_tokens(base_text) > max_tokens:
            lines = base_text.splitlines()
            while lines and self._count_tokens("\n".join(lines)) > max_tokens:
                lines.pop()
            return "\n".join(lines)
        blocks = self._build_symbol_blocks(self._rank_files(all_files))
        fitted = self._fit_blocks_to_budget(blocks, base_text, max_tokens)
        if fitted:
            return f"{base_text}\n\nKey Definitions:{''.join(b[1] for b in fitted)}"
        return base_text

