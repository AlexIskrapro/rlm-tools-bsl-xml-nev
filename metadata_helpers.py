from __future__ import annotations

import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from lxml import etree

SKIP_DIRS = {
    ".git",
    ".idea",
    ".vscode",
    "node_modules",
    "build",
    "dist",
    "out",
    "__pycache__",
}

XML_SUFFIXES = {".xml"}
BSL_SUFFIXES = {".bsl", ".os"}

CALL_PATTERN = re.compile(
    r"(?P<call>[A-Za-zА-Яа-я_][A-Za-zА-Яа-я0-9_]*\s*\()",
    re.IGNORECASE,
)

METHOD_PATTERN = re.compile(
    r"^\s*(Процедура|Функция|Procedure|Function)\s+(?P<name>[A-Za-zА-Яа-я_][A-Za-zА-Яа-я0-9_]*)",
    re.IGNORECASE,
)


@dataclass
class MetadataObject:
    name: str
    kind: str
    xml_path: str
    module_paths: List[str]
    forms: List[str]
    commands: List[str]
    requisites: List[str]
    tabular_sections: List[str]


@lru_cache(maxsize=4096)
def parse_xml(xml_path: str):
    parser = etree.XMLParser(recover=True, huge_tree=True)
    tree = etree.parse(xml_path, parser)
    return tree.getroot()


def local_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def iter_elements(root, names: Iterable[str]):
    wanted = set(names)
    for elem in root.iter():
        tag = getattr(elem, "tag", None)
        if not isinstance(tag, str):
            continue
        if local_name(tag) in wanted:
            yield elem


def extract_name(elem) -> Optional[str]:
    for attr_name in ("name", "Name"):
        value = elem.attrib.get(attr_name)
        if value:
            return value.strip()

    for child in elem:
        child_tag = getattr(child, "tag", None)
        if not isinstance(child_tag, str):
            continue
        child_name = local_name(child_tag)
        if child_name in {"name", "Name"}:
            text = (child.text or "").strip()
            if text:
                return text

    text = (elem.text or "").strip()
    return text or None


def detect_kind(xml_path: Path) -> str:
    path_parts_lower = [part.lower() for part in xml_path.parts]

    mapping = {
        "catalogs": "Catalog",
        "documents": "Document",
        "commonmodules": "CommonModule",
        "commonforms": "CommonForm",
        "accumulationregisters": "AccumulationRegister",
        "informationregisters": "InformationRegister",
        "accountingregisters": "AccountingRegister",
        "constants": "Constant",
        "dataprocessors": "DataProcessor",
        "reports": "Report",
        "enums": "Enum",
        "chartsofaccounts": "ChartOfAccounts",
        "chartsofcharacteristictypes": "ChartOfCharacteristicTypes",
        "tasks": "Task",
        "businessprocesses": "BusinessProcess",
        "sequences": "Sequence",
        "documentjournals": "DocumentJournal",
        "subsystems": "Subsystem",
    }

    for folder_name, kind in mapping.items():
        if folder_name in path_parts_lower:
            return kind

    return "Unknown"


def iter_metadata_xml(project_path: Path):
    for file in project_path.rglob("*.xml"):
        if not file.is_file():
            continue
        if any(part in SKIP_DIRS for part in file.parts):
            continue
        yield file


def read_text_safely(path: Path) -> str:
    encodings = ("utf-8", "utf-8-sig", "cp1251", "utf-16", "latin-1")
    for encoding in encodings:
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
        except Exception:
            continue
    return path.read_text(errors="ignore")


def find_related_modules(object_xml_path: Path) -> List[str]:
    result: List[str] = []
    ext_dir = object_xml_path.parent / "Ext"
    if not ext_dir.exists():
        return result

    for file in sorted(ext_dir.rglob("*")):
        if file.is_file() and file.suffix.lower() in BSL_SUFFIXES:
            result.append(str(file))

    return result


def find_forms(root) -> List[str]:
    forms = []
    for elem in iter_elements(root, {"Form", "ManagedForm", "OrdinaryForm"}):
        name = extract_name(elem)
        if name:
            forms.append(name)
    return sorted(set(forms))


def find_commands(root) -> List[str]:
    commands = []
    for elem in iter_elements(root, {"Command"}):
        name = extract_name(elem)
        if name:
            commands.append(name)
    return sorted(set(commands))


def find_requisites(root) -> List[str]:
    requisites = []
    for elem in iter_elements(root, {"Requisite", "Attribute", "StandardAttribute"}):
        name = extract_name(elem)
        if name:
            requisites.append(name)
    return sorted(set(requisites))


def find_tabular_sections(root) -> List[str]:
    sections = []
    for elem in iter_elements(root, {"TabularSection"}):
        name = extract_name(elem)
        if name:
            sections.append(name)
    return sorted(set(sections))


def build_metadata_object(xml_path: Path) -> MetadataObject:
    root = parse_xml(str(xml_path))
    return MetadataObject(
        name=xml_path.stem,
        kind=detect_kind(xml_path),
        xml_path=str(xml_path),
        module_paths=find_related_modules(xml_path),
        forms=find_forms(root),
        commands=find_commands(root),
        requisites=find_requisites(root),
        tabular_sections=find_tabular_sections(root),
    )


def install_metadata_helpers(namespace: dict, base_path: str) -> None:
    project = Path(base_path)

    def project_summary() -> Dict[str, Any]:
        counters: Dict[str, int] = {}
        samples: Dict[str, List[str]] = {}
        processed_files = 0
        skipped_files: List[Dict[str, str]] = []

        for xml_file in iter_metadata_xml(project):
            try:
                obj = build_metadata_object(xml_file)
                processed_files += 1
                counters[obj.kind] = counters.get(obj.kind, 0) + 1
                samples.setdefault(obj.kind, [])
                if len(samples[obj.kind]) < 10:
                    samples[obj.kind].append(obj.name)
            except Exception as exc:
                skipped_files.append({"file": str(xml_file), "error": str(exc)})

        return {
            "project_path": str(project),
            "processed_xml_files": processed_files,
            "skipped_xml_files_count": len(skipped_files),
            "skipped_xml_files_preview": skipped_files[:20],
            "object_counts": dict(sorted(counters.items())),
            "samples": dict(sorted(samples.items())),
        }

    def list_metadata_objects(kind_filter: Optional[str] = None) -> List[Dict[str, Any]]:
        result: List[Dict[str, Any]] = []

        for xml_file in iter_metadata_xml(project):
            try:
                obj = build_metadata_object(xml_file)
                if kind_filter and obj.kind.lower() != kind_filter.lower():
                    continue
                result.append({
                    "name": obj.name,
                    "kind": obj.kind,
                    "xml_path": obj.xml_path,
                })
            except Exception:
                continue

        return sorted(result, key=lambda x: (x["kind"], x["name"]))

    def get_metadata_object(object_name: str) -> Dict[str, Any]:
        object_name_lower = object_name.lower()

        for xml_file in iter_metadata_xml(project):
            if xml_file.stem.lower() != object_name_lower:
                continue
            return asdict(build_metadata_object(xml_file))

        raise FileNotFoundError(f"Metadata object not found: {object_name}")

    def find_requisite_usage(requisite_name: str, max_results: int = 100) -> List[Dict[str, Any]]:
        pattern = re.compile(
            rf"(?<![A-Za-zА-Яа-я0-9_]){re.escape(requisite_name)}(?![A-Za-zА-Яа-я0-9_])",
            re.IGNORECASE,
        )

        hits: List[Dict[str, Any]] = []

        for file in project.rglob("*"):
            if not file.is_file():
                continue
            if any(part in SKIP_DIRS for part in file.parts):
                continue
            if file.suffix.lower() not in (XML_SUFFIXES | BSL_SUFFIXES):
                continue

            try:
                text = read_text_safely(file)
            except Exception:
                continue

            for idx, line in enumerate(text.splitlines(), start=1):
                if pattern.search(line):
                    hits.append({
                        "file": str(file),
                        "line_no": idx,
                        "line": line.strip(),
                    })
                    if len(hits) >= max_results:
                        return hits

        return hits

    def find_register_usage(register_name: str, max_results: int = 100) -> List[Dict[str, Any]]:
        aliases = [
            register_name,
            f"РегистрыНакопления.{register_name}",
            f"РегистрыСведений.{register_name}",
            f"РегистрыБухгалтерии.{register_name}",
            f"AccumulationRegisters.{register_name}",
            f"InformationRegisters.{register_name}",
            f"AccountingRegisters.{register_name}",
        ]

        pattern = re.compile("|".join(re.escape(alias) for alias in aliases), re.IGNORECASE)

        hits: List[Dict[str, Any]] = []

        for file in project.rglob("*"):
            if not file.is_file():
                continue
            if any(part in SKIP_DIRS for part in file.parts):
                continue
            if file.suffix.lower() not in (XML_SUFFIXES | BSL_SUFFIXES):
                continue

            try:
                text = read_text_safely(file)
            except Exception:
                continue

            for idx, line in enumerate(text.splitlines(), start=1):
                if pattern.search(line):
                    hits.append({
                        "file": str(file),
                        "line_no": idx,
                        "line": line.strip(),
                    })
                    if len(hits) >= max_results:
                        return hits

        return hits

    def build_call_graph(max_edges: int = 500) -> List[Dict[str, Any]]:
        edges: List[Dict[str, Any]] = []

        ignored_calls = {
            "если", "тогда", "иначе", "иначеесли",
            "for", "while", "if", "and", "or", "not", "case", "try",
        }

        for file in project.rglob("*"):
            if not file.is_file():
                continue
            if any(part in SKIP_DIRS for part in file.parts):
                continue
            if file.suffix.lower() not in BSL_SUFFIXES:
                continue

            try:
                text = read_text_safely(file)
            except Exception:
                continue

            current_method = "<module>"

            for idx, line in enumerate(text.splitlines(), start=1):
                method_match = METHOD_PATTERN.search(line)
                if method_match:
                    current_method = method_match.group("name")

                for match in CALL_PATTERN.finditer(line):
                    target = match.group("call").rstrip("(").strip()

                    if target.lower() in ignored_calls:
                        continue

                    edges.append({
                        "source_file": str(file),
                        "source_method": current_method,
                        "target_call": target,
                        "line_no": idx,
                    })

                    if len(edges) >= max_edges:
                        return edges

        return edges

    namespace["project_summary"] = project_summary
    namespace["list_metadata_objects"] = list_metadata_objects
    namespace["get_metadata_object"] = get_metadata_object
    namespace["find_requisite_usage"] = find_requisite_usage
    namespace["find_register_usage"] = find_register_usage
    namespace["build_call_graph"] = build_call_graph