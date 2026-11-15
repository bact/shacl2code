# Copyright (c) 2024 Joshua Watt
#
# SPDX-License-Identifier: MIT
"""Python language binding renderer"""

import ast
import keyword
import re
from pathlib import Path

from jinja2 import TemplateRuntimeError

from .common import JinjaTemplateRender
from .lang import TEMPLATE_DIR, language
from ..util import convert_version_string

DATATYPE_CLASSES = {
    "http://www.w3.org/2001/XMLSchema#string": "StringProp",
    "http://www.w3.org/2001/XMLSchema#anyURI": "AnyURIProp",
    "http://www.w3.org/2001/XMLSchema#integer": "IntegerProp",
    "http://www.w3.org/2001/XMLSchema#positiveInteger": "PositiveIntegerProp",
    "http://www.w3.org/2001/XMLSchema#nonNegativeInteger": "NonNegativeIntegerProp",
    "http://www.w3.org/2001/XMLSchema#boolean": "BooleanProp",
    "http://www.w3.org/2001/XMLSchema#decimal": "FloatProp",
    "http://www.w3.org/2001/XMLSchema#dateTime": "DateTimeProp",
    "http://www.w3.org/2001/XMLSchema#dateTimeStamp": "DateTimeStampProp",
}

DATATYPE_PYTHON_TYPES = {
    "http://www.w3.org/2001/XMLSchema#string": "str",
    "http://www.w3.org/2001/XMLSchema#anyURI": "str",
    "http://www.w3.org/2001/XMLSchema#integer": "int",
    "http://www.w3.org/2001/XMLSchema#positiveInteger": "int",
    "http://www.w3.org/2001/XMLSchema#nonNegativeInteger": "int",
    "http://www.w3.org/2001/XMLSchema#boolean": "bool",
    "http://www.w3.org/2001/XMLSchema#decimal": "float",
    "http://www.w3.org/2001/XMLSchema#dateTime": "datetime",
    "http://www.w3.org/2001/XMLSchema#dateTimeStamp": "datetime",
}


# Names a generated property would collide with; varname() renames it instead.
#
# Class names get the same renaming ("None" -> "None_", "walk" -> "walk_");
# one landing on another module-level name (e.g. "Property", "Optional")
# fails generation via check_no_shadowed_names().
SHACLOBJECT_RESERVED_WORDS = {
    "AUTO_NAMED_INDIVIDUALS",
    "CLASSES",
    "CLOSED",
    "COMPACT_TYPE",
    "ID_ALIAS",
    "IS_ABSTRACT",
    "IS_DEPRECATED",
    "NAMED_INDIVIDUALS",
    "NODE_KIND",
    "ONTOLOGY",
    "PROPERTIES",
    "TYPE",
    "decode",
    "encode",
    "get_compact_type",
    "get_id",
    "get_type",
    "iter_objects",
    "link_helper",
    "property_keys",
    "set_id",
    "walk",
}


def varname(*name):
    """Make a valid Python variable name."""
    name = "_".join(name)
    # Any invalid characters at the beginning of the name are removed (except "@")
    name = re.sub(r"^[^a-zA-Z0-9_@]*", "", name)
    # Any other invalid characters are replaced with "_" (including "@")
    name = re.sub(r"[^a-zA-Z0-9_]", "_", name)
    # Consolidate runs of "_" to a single one
    name = re.sub(r"__+", "_", name)
    # Append '_' to avoid collisions with Python or SHACLObject keywords
    while keyword.iskeyword(name) or name in SHACLOBJECT_RESERVED_WORDS:
        name = name + "_"
    return name


def prop_element_pytype(prop, classes):
    """Python type of a single element of prop, ignoring container shape.

    Object-reference properties resolve to ``Union[str, 'ClassName']``, since
    they may be set from either an id string or the referenced object.
    """
    if prop.enum_values:
        return "str"
    if prop.class_id:
        return "Union[str, '" + varname(*classes.get(prop.class_id).clsname) + "']"
    return DATATYPE_PYTHON_TYPES[prop.datatype]


def is_effectively_extensible(cls, classes):
    """Whether a class or any ancestor is extensible.

    Generated classes inherit __init__, so a subclass of an extensible class
    accepts ``typ`` even when its own ``is_extensible`` is unset.
    """
    return cls.is_extensible or any(
        is_effectively_extensible(classes.get(pid), classes) for pid in cls.parent_ids
    )


def _target_names(target):
    """Names bound by an assignment target, unpacking tuples/lists."""
    if isinstance(target, ast.Name):
        return [target.id]
    if isinstance(target, ast.Starred):
        return _target_names(target.value)
    if isinstance(target, (ast.Tuple, ast.List)):
        return [n for t in target.elts for n in _target_names(t)]
    return []


def _is_overload(stmt) -> bool:
    """Whether a def is an @overload stub, which may repeat a name."""
    for dec in stmt.decorator_list:
        if isinstance(dec, ast.Name) and dec.id == "overload":
            return True
        if isinstance(dec, ast.Attribute) and dec.attr == "overload":
            return True
    return False


# Non-dunder builtins of every supported Python (3.9-3.14, with site), fixed
# so the check doesn't depend on the generating interpreter.
_BUILTIN_NAMES = frozenset("""
    ArithmeticError AssertionError AttributeError BaseException
    BaseExceptionGroup BlockingIOError BrokenPipeError BufferError
    BytesWarning ChildProcessError ConnectionAbortedError ConnectionError
    ConnectionRefusedError ConnectionResetError DeprecationWarning EOFError
    Ellipsis EncodingWarning EnvironmentError Exception ExceptionGroup
    FileExistsError FileNotFoundError FloatingPointError FutureWarning
    GeneratorExit IOError ImportError ImportWarning IndentationError
    IndexError InterruptedError IsADirectoryError KeyError KeyboardInterrupt
    LookupError MemoryError ModuleNotFoundError NameError NotADirectoryError
    NotImplemented NotImplementedError OSError OverflowError
    PendingDeprecationWarning PermissionError ProcessLookupError
    PythonFinalizationError RecursionError ReferenceError ResourceWarning
    RuntimeError RuntimeWarning StopAsyncIteration StopIteration SyntaxError
    SyntaxWarning SystemError SystemExit TabError TimeoutError TypeError
    UnboundLocalError UnicodeDecodeError UnicodeEncodeError UnicodeError
    UnicodeTranslateError UnicodeWarning UserWarning ValueError Warning
    ZeroDivisionError abs aiter all anext any ascii bin bool breakpoint
    bytearray bytes callable chr classmethod compile complex copyright
    credits delattr dict dir divmod enumerate eval exec exit filter float
    format frozenset getattr globals hasattr hash help hex id input int
    isinstance issubclass iter len license list locals map max memoryview
    min next object oct open ord pow print property quit range repr reversed
    round set setattr slice sorted staticmethod str sum super tuple type
    vars zip
    """.split())

_FUNC_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)
_COMP_SCOPES = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)


def _scope_locals(scope):
    """Names a function, lambda or comprehension binds in its own scope.

    Bindings it doesn't model (e.g. a walrus or match capture) are left
    out, so an unsure load counts as global: that only flags more.
    """
    if isinstance(scope, _COMP_SCOPES):
        todo = [g.target for g in scope.generators]
    else:
        body = scope.body
        todo = [scope.args, *(body if isinstance(body, list) else [body])]
    names = set()
    while todo:
        node = todo.pop()
        if isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            names.add(node.id)
        elif isinstance(node, ast.arg):
            names.add(node.arg)
        elif isinstance(node, ast.alias):
            names.add((node.asname or node.name).split(".")[0])
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
            continue
        if not isinstance(node, _FUNC_SCOPES + _COMP_SCOPES):
            todo.extend(ast.iter_child_nodes(node))
    return names


def _used_builtins(tree, own_classes=()):
    """Builtin names the module loads from global scope, so a module-level
    rebinding of one is checked as a dup.

    A load shadowed by an enclosing function, lambda or comprehension isn't
    a builtin use. Neither is one inside own_classes (the model's classes),
    which refer to each other: a model class named "Warning" is only a
    clash if the rest of the module also uses the builtin.
    """
    used = set()

    def walk(node, shadowed):
        inner = shadowed
        if isinstance(node, _FUNC_SCOPES + _COMP_SCOPES):
            inner = shadowed | _scope_locals(node)
        for field, value in ast.iter_fields(node):
            # Decorators, defaults and annotations run in the enclosing scope.
            s = inner if field == "body" or isinstance(node, _COMP_SCOPES) else shadowed
            for child in value if isinstance(value, list) else [value]:
                if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                    if child.id not in s:
                        used.add(child.id)
                elif isinstance(child, ast.AST):
                    walk(child, s)

    for stmt in tree.body:
        if not (isinstance(stmt, ast.ClassDef) and stmt.name in own_classes):
            walk(stmt, frozenset())
    return used & _BUILTIN_NAMES


# Statement kinds with their own scope: a walrus in their BODY doesn't bind
# at module scope. Their other fields (decorators, argument defaults/
# annotations, class bases/keywords) still run at module scope when the
# def/class statement executes, so those are walked, not skipped.
_WALRUS_SCOPE_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef)


def _reject_module_walrus(tree, filename):
    """Raise if a walrus assignment appears anywhere at module scope.

    A comprehension/generator expression is NOT a scope boundary here: PEP
    572 binds its walrus target in the nearest enclosing non-comprehension
    scope, which -- since a function/lambda/class body stops this walk --
    is always module scope by the time this walk reaches one.

    _scope_bindings doesn't model the binding a walrus introduces, so this
    runs once upfront rather than checking each statement kind separately.
    """
    where = filename or "<generated>"

    def walk(node):
        for name, value in ast.iter_fields(node):
            if isinstance(node, _WALRUS_SCOPE_DEFS) and name == "body":
                continue
            for child in value if isinstance(value, list) else [value]:
                if not isinstance(child, ast.AST):
                    continue
                if isinstance(child, ast.NamedExpr):
                    raise TemplateRuntimeError(
                        f"{where}: name-collision check does not understand "
                        f"module-level NamedExpr at line {child.lineno} "
                        "(walrus assignment); extend _scope_bindings"
                    )
                walk(child)

    walk(tree)


def _scope_bindings(body, filename=None, prebound=None, star_names=None):
    """Names a statement list binds, as ({name: lineno}, duplicates).

    Only understands the module-level statement kinds the Python templates
    actually emit: imports, class/function defs, (ann/aug)assignments, a
    bare expression statement, pass, if, and a try restricted to a plain
    body/except/else (no ``finally``, no ``except ... as name``). Anything
    else -- e.g. a `global` statement or a `for`/`while`/`with`/`match` --
    raises, rather than silently missing a binding it doesn't model. (A
    module-level walrus is rejected upfront by _reject_module_walrus,
    before this is called.) This covers module-level statements only:
    function and class bodies aren't walked, so e.g. a ``global x`` plus an
    assignment inside a function goes unnoticed.

    Mutually exclusive branches (if/else, try/except) are merged rather than
    compared, so a name defined in both arms isn't a redefinition. A try's
    body and orelse run as one sequential path, and each handler is an
    alternative to that path.

    A name bound by ``from __future__ import ...`` is not tracked: it's a
    compiler directive consumed before the module runs (e.g. `annotations`
    is briefly bound to a `_Feature` object), so a class reusing that name
    later harmlessly replaces a value nothing else in the module reads.

    star_names maps a module name to the names ``from .<module> import *``
    binds; any other star import raises.

    prebound seeds the returned scope with pre-existing bindings, keyed by a
    sentinel lineno (0: a used builtin, -1: a sibling submodule); only
    meaningful on the outermost call, since nested calls merge into the
    caller's scope.
    """
    names: dict = dict(prebound) if prebound else {}
    dups: list = []

    def add(name, lineno):
        if name in names:
            dups.append((name, names[name], lineno))
        else:
            names[name] = lineno

    def branches(*bodies):
        merged: dict = {}
        for b in bodies:
            sub_names, sub_dups = _scope_bindings(b, filename, star_names=star_names)
            dups.extend(sub_dups)
            for n, lineno in sub_names.items():
                merged.setdefault(n, lineno)
        for n, lineno in merged.items():
            add(n, lineno)

    def unsupported(stmt, detail=None):
        where = filename or "<generated>"
        msg = (
            f"{where}: name-collision check does not understand module-level "
            f"{type(stmt).__name__} at line {stmt.lineno}"
        )
        if detail:
            msg += f" ({detail})"
        raise TemplateRuntimeError(msg + "; extend _scope_bindings")

    overload = None
    for stmt in body:
        prev_overload, overload = overload, None
        if isinstance(stmt, ast.Import):
            for a in stmt.names:
                add(a.asname or a.name.split(".")[0], stmt.lineno)
        elif isinstance(stmt, ast.ImportFrom):
            if stmt.module == "__future__":
                continue
            for a in stmt.names:
                if a.name != "*":
                    add(a.asname or a.name, stmt.lineno)
                    continue
                exported = (star_names or {}).get(stmt.module)
                if stmt.level != 1 or exported is None:
                    src = "." * stmt.level + (stmt.module or "")
                    unsupported(stmt, f"`from {src} import *`, exports unknown")
                for n in exported:
                    add(n, stmt.lineno)
        elif isinstance(stmt, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            is_def = not isinstance(stmt, ast.ClassDef)
            # A run of @overload defs and the def after it bind one name.
            if not (is_def and stmt.name == prev_overload):
                add(stmt.name, stmt.lineno)
            if is_def and _is_overload(stmt):
                overload = stmt.name
        elif isinstance(stmt, ast.Assign):
            for t in stmt.targets:
                for n in _target_names(t):
                    add(n, stmt.lineno)
        elif isinstance(stmt, ast.AnnAssign):
            for n in _target_names(stmt.target):
                add(n, stmt.lineno)
        elif isinstance(stmt, (ast.AugAssign, ast.Expr, ast.Pass)):
            pass  # AugAssign augments an existing name; binds nothing new.
        elif isinstance(stmt, ast.If):
            branches(stmt.body, stmt.orelse)
        elif isinstance(stmt, ast.Try):
            if stmt.finalbody:
                unsupported(stmt, "try/finally")
            if any(h.name is not None for h in stmt.handlers):
                unsupported(stmt, "except ... as name")
            branches(stmt.body + stmt.orelse, *[h.body for h in stmt.handlers])
        else:
            unsupported(stmt)

    return names, dups


def _extract_all(text: str, filename: str):
    """The names a module's static ``__all__`` lists, or None if it has none.

    Supports only ``__all__ = [...]`` and ``__all__ += [...]`` of string
    literals, at module level or in a module-level try body. Any other
    mention of the name __all__ raises. Dynamic access such as
    ``globals()["__all__"]`` isn't detected.
    """
    tree = ast.parse(text, filename=filename)
    names = None
    collected = 0

    def collect(node):
        nonlocal names, collected
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target, op = node.targets[0], "="
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add):
            target, op = node.target, "+="
        else:
            return
        if not (isinstance(target, ast.Name) and target.id == "__all__"):
            return
        if op == "+=" and names is None:
            return  # unsupported; the mention count below raises
        if not (
            isinstance(node.value, (ast.List, ast.Tuple))
            and all(
                isinstance(e, ast.Constant) and isinstance(e.value, str)
                for e in node.value.elts
            )
        ):
            raise TemplateRuntimeError(
                f"{filename}: line {node.lineno}: __all__ {op} ... must be "
                "a literal list/tuple of strings"
            )
        entries = [e.value for e in node.value.elts]
        names = entries if op == "=" else names + entries
        collected += 1

    for node in tree.body:
        collect(node)
        if isinstance(node, ast.Try):
            for sub in node.body:
                collect(sub)

    # Each identifier spelled __all__ (name, def, class, import, alias)
    # must be one collected above.
    mentions = sum(
        "__all__" in (getattr(n, "id", None), getattr(n, "name", None))
        or getattr(n, "asname", None) == "__all__"
        for n in ast.walk(tree)
    )
    if mentions != collected:
        raise TemplateRuntimeError(f"{filename}: unsupported __all__ construction")
    return names


def check_no_shadowed_names(
    text: str, filename: str, class_iris=None, star_names=None, submodules=None
) -> None:
    """Reject generated Python that binds one top-level name twice.

    A model-derived class or constant landing on a name the module already
    imports, or a builtin it uses, silently rebinds it -- a class named
    "Optional" or "str", for instance, replaces that name for every use
    after it, including inside function bodies defined earlier. Parsing the
    rendered output catches such collisions for every generated module, with
    no per-module reserved-word list to maintain. Only module-level bindings
    are checked (see _scope_bindings).

    class_iris, if given, maps a model class's Python name to its source
    IRI(s), to name in the error; loads inside those classes don't count as
    builtin uses (see _used_builtins).

    star_names is as in _scope_bindings. submodules, if not None, marks the
    text as a package's __init__ and lists its sibling module names: Python
    binds each as a package attribute once anything imports it, so all of
    them count as bound. A package __init__ binding __getattr__ raises, as
    lazy attribute access isn't modeled.
    """
    try:
        tree = ast.parse(text, filename=filename)
    except SyntaxError as e:
        raise TemplateRuntimeError(
            f"{filename}: generated invalid Python: {e}"
        ) from None

    _reject_module_walrus(tree, filename)

    prebound = {n: 0 for n in _used_builtins(tree, class_iris or ())}
    for n in submodules or ():
        prebound.setdefault(n, -1)
    names, dups = _scope_bindings(
        tree.body, filename, prebound=prebound, star_names=star_names
    )
    if submodules is not None and "__getattr__" in names:
        raise TemplateRuntimeError(
            f"{filename}: line {names['__getattr__']}: package __init__ binds "
            "__getattr__; the name-collision check does not model lazy "
            "attribute access"
        )
    if dups:

        def describe(n, first, second):
            if first == 0:
                loc = (
                    f"{n!r} shadows a builtin used by the generated code "
                    f"(line {second})"
                )
            elif first == -1:
                loc = (
                    f"{n!r} shadows this package's {n!r} submodule, which "
                    f"Python binds as a package attribute (line {second})"
                )
            else:
                loc = f"{n!r} (line {first}, again on line {second})"
            iris = class_iris.get(n) if class_iris else None
            if iris:
                loc += f" [class: {', '.join(iris)}]"
            return loc

        detail = "; ".join(
            describe(n, first, second) for n, first, second in sorted(dups)
        )
        raise TemplateRuntimeError(
            f"{filename}: generated code binds the same top-level name twice: "
            f"{detail}. A model name most likely collides with an import or "
            "another class; rename it in the model or context."
        )


@language("python")
class PythonRender(JinjaTemplateRender):
    """Render Python Language Bindings."""

    HELP = "Python Language Bindings"

    # model.py renders before __init__.py, whose `from .model import *`
    # validate_render expands from model.py's __all__.
    FILES = (
        "model.py",
        "model.pyi",
        "__init__.py",
    )
    MAIN_FILES = ("cmd.py", "cmd.pyi", "__main__.py")

    def __init__(self, args):
        super().__init__(args)
        self.__output = args.output
        self.__use_slots = args.use_slots
        self.__include_main = args.include_main == "yes"
        self.__version_str = args.version
        if args.version:
            self.__version = repr(convert_version_string(args.version))
        else:
            self.__version = ""
        self.__class_iris = {}
        # Rendered .py module stem -> its static __all__.
        self.__module_all = {}
        files = self.FILES + (self.MAIN_FILES if self.__include_main else ())
        self.__submodules = {Path(f).stem for f in files} - {"__init__"}

    @classmethod
    def get_arguments(cls, parser):
        parser.add_argument(
            "--output",
            "-o",
            type=Path,
            help="Output directory",
            required=True,
        )
        parser.add_argument(
            "--include-main",
            choices=("yes", "no"),
            default="yes",
            help="Generate a main function for the module. Default is '%(default)s'",
        )
        parser.add_argument(
            "--use-slots",
            choices=("auto", "yes", "no"),
            default="auto",
            help=(
                "Use __slot__ to reduce memory usage. "
                "Slots prevents multiple inheritance. Default is %(default)s"
            ),
        )
        parser.add_argument(
            "--version",
            help="Specify model version",
        )

    def get_outputs(self):
        t = TEMPLATE_DIR / "python"
        self.__output.mkdir(parents=True, exist_ok=True)

        def get_file(name):
            return self.__output / name, t / (name + ".j2"), {}

        for s in self.FILES:
            yield get_file(s)

        if self.__include_main:
            for s in self.MAIN_FILES:
                yield get_file(s)

    def get_extra_env(self):
        return {
            "varname": varname,
            "prop_element_pytype": prop_element_pytype,
            "is_effectively_extensible": is_effectively_extensible,
            "DATATYPE_CLASSES": DATATYPE_CLASSES,
            "DATATYPE_PYTHON_TYPES": DATATYPE_PYTHON_TYPES,
        }

    def validate_render(self, text, name):
        # Backstop for every generated module: a model name landing on a
        # name the module already binds would otherwise silently shadow it.
        if not name.endswith((".py.j2", ".pyi.j2")):
            return
        filename = name[: -len(".j2")]
        stem, suffix = Path(filename).stem, Path(filename).suffix
        check_no_shadowed_names(
            text,
            filename,
            class_iris=self.__class_iris,
            # Stubs' __all__ isn't recorded, so a stub's star import raises.
            star_names=self.__module_all if suffix == ".py" else None,
            submodules=self.__submodules if stem == "__init__" else None,
        )
        if suffix == ".py" and stem != "__init__":
            self.__module_all[stem] = _extract_all(text, filename)

    def get_additional_render_args(self, model):
        self.__class_iris = {}
        for cls in model.classes:
            self.__class_iris.setdefault(varname(*cls.clsname), []).append(cls._id)

        if self.__use_slots == "auto":
            use_slots = all(len(cls.parent_ids) <= 1 for cls in model.classes)
        elif self.__use_slots == "yes":
            use_slots = True
        else:
            use_slots = False
        return {
            "use_slots": use_slots,
            "include_main": self.__include_main,
            "version_str": self.__version_str,
            "version": self.__version,
        }
