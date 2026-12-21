"""Front end: pycparser AST -> control flow graph over a small C subset."""
from __future__ import annotations

from dataclasses import dataclass, field

from pycparser import c_parser, c_ast

_ExprStmt = getattr(c_ast, "ExprStmt", None)


class Unsupported(Exception):
    """Raised when the input uses a construct outside the supported subset."""


@dataclass
class Stmt:
    kind: str                      # assign | assign_array | assert | guard | return | skip
    var: str | None = None         # target variable for 'assign'
    expr: c_ast.Node | None = None # right-hand side / condition / asserted expr
    arr: str | None = None         # target array for 'assign_array'
    index: c_ast.Node | None = None
    line: int = 0


@dataclass
class CFG:
    nodes: dict[int, Stmt]
    succs: dict[int, list[tuple[int, tuple | None]]]   # u -> [(v, (cond_expr, truth) | None)]
    entry: int
    params: list[str]
    vars: list[str]
    arrays: dict[str, int]
    constants: list[int]
    filename: str = "<input>"
    func_name: str = "main"


def _line(node, default=0) -> int:
    c = getattr(node, "coord", None)
    return c.line if c is not None else default


def parse_int(text: str) -> int:
    s = text.strip().rstrip("uUlL")
    try:
        return int(s, 0)
    except ValueError:
        return int(s, 10)


class _Builder:
    def __init__(self):
        self.nodes: dict[int, Stmt] = {}
        self.succs: dict[int, list] = {}
        self.next_id = 0
        self.break_stack: list[int] = []
        self.continue_stack: list[int] = []

    # ------------------------------------------------------------ plumbing
    def new_node(self, kind: str, **kw) -> int:
        nid = self.next_id
        self.next_id += 1
        self.nodes[nid] = Stmt(kind, **kw)
        self.succs[nid] = []
        return nid

    def edge(self, u: int, v: int, cond=None):
        self.succs[u].append((v, cond))

    def connect(self, exits: list, target: int):
        for (u, cond) in exits:
            self.edge(u, target, cond)

    # ------------------------------------------------------------ blocks
    def build_block(self, items, line=0):
        entry = None
        exits: list = []
        for it in items:
            e, x = self.build_stmt(it)
            if e is None:
                continue
            if entry is None:
                entry = e
            else:
                self.connect(exits, e)
            exits = x
        if entry is None:
            nid = self.new_node("skip", line=line)
            return nid, [(nid, None)]
        return entry, exits

    # ------------------------------------------------------------ statements
    def build_stmt(self, node):
        if node is None:
            return None, []
        if isinstance(node, c_ast.Compound):
            return self.build_block(node.block_items or [], _line(node))
        if isinstance(node, c_ast.Decl):
            return self.build_decl(node)
        if isinstance(node, c_ast.If):
            return self.build_if(node)
        if isinstance(node, c_ast.While):
            return self.build_while(node)
        if isinstance(node, c_ast.For):
            return self.build_for(node)
        if isinstance(node, c_ast.DoWhile):
            return self.build_dowhile(node)
        if isinstance(node, c_ast.Return):
            n = self.new_node("return", expr=node.expr, line=_line(node))
            return n, []
        if isinstance(node, c_ast.Break):
            n = self.new_node("skip", line=_line(node))
            if not self.break_stack:
                raise Unsupported("break outside a loop")
            self.edge(n, self.break_stack[-1])
            return n, []
        if isinstance(node, c_ast.Continue):
            n = self.new_node("skip", line=_line(node))
            if not self.continue_stack:
                raise Unsupported("continue outside a loop")
            self.edge(n, self.continue_stack[-1])
            return n, []
        if isinstance(node, c_ast.EmptyStatement):
            n = self.new_node("skip", line=_line(node))
            return n, [(n, None)]
        if _ExprStmt is not None and isinstance(node, _ExprStmt):
            return self.build_expr_stmt(node.expr, _line(node))
        # pycparser 3.x: expression statements appear directly as expression nodes
        if isinstance(node, (c_ast.Assignment, c_ast.UnaryOp, c_ast.FuncCall,
                             c_ast.BinaryOp, c_ast.TernaryOp, c_ast.Cast,
                             c_ast.ID, c_ast.Constant, c_ast.ArrayRef,
                             c_ast.ExprList)):
            return self.build_expr_stmt(node, _line(node))
        raise Unsupported("statement %s" % type(node).__name__)

    def build_decl(self, d):
        if isinstance(d.type, c_ast.ArrayDecl):
            if d.init is not None:
                raise Unsupported("array initializer")
            return None, []
        if d.init is not None:
            n = self.new_node("assign", var=d.name, expr=d.init, line=_line(d))
            return n, [(n, None)]
        return None, []

    def build_expr_stmt(self, expr, line):
        if isinstance(expr, c_ast.FuncCall):
            name = expr.name.name if isinstance(expr.name, c_ast.ID) else None
            if name == "assert":
                args = expr.args.exprs if expr.args is not None else []
                if len(args) != 1:
                    raise Unsupported("assert expects one argument")
                n = self.new_node("assert", expr=args[0], line=line)
                return n, [(n, None)]
            raise Unsupported("function call to %r" % (name,))
        if isinstance(expr, c_ast.Assignment):
            return self.build_assignment(expr, line)
        if isinstance(expr, c_ast.UnaryOp) and expr.op in ("p++", "p--", "++", "--"):
            if not isinstance(expr.expr, c_ast.ID):
                raise Unsupported("%s on non-variable" % expr.op)
            op = "+" if "+" in expr.op else "-"
            rhs = c_ast.BinaryOp(op=op, left=c_ast.ID(name=expr.expr.name),
                                 right=c_ast.Constant(type="int", value="1"),
                                 coord=expr.expr.coord)
            n = self.new_node("assign", var=expr.expr.name, expr=rhs, line=line)
            return n, [(n, None)]
        # any other expression used as a statement: evaluate it (for its checks)
        n = self.new_node("eval", expr=expr, line=line)
        return n, [(n, None)]

    def build_assignment(self, expr, line):
        op = expr.op
        lv, rv = expr.lvalue, expr.rvalue
        if isinstance(lv, c_ast.ID):
            if op != "=":
                rv = c_ast.BinaryOp(op=op[:-1], left=c_ast.ID(name=lv.name), right=rv,
                                    coord=getattr(expr, "coord", None))
            n = self.new_node("assign", var=lv.name, expr=rv, line=line)
            return n, [(n, None)]
        if isinstance(lv, c_ast.ArrayRef) and isinstance(lv.name, c_ast.ID) and op == "=":
            n = self.new_node("assign_array", arr=lv.name.name, index=lv.subscript,
                              expr=rv, line=line)
            return n, [(n, None)]
        raise Unsupported("assignment form %s" % op)

    def build_if(self, node):
        g = self.new_node("guard", expr=node.cond, line=_line(node))
        exits: list = []
        if node.iftrue is None:
            exits.append((g, (node.cond, True)))
        else:
            e1, x1 = self.build_stmt(node.iftrue)
            if e1 is None:
                exits.append((g, (node.cond, True)))
            else:
                self.edge(g, e1, (node.cond, True))
                exits += x1
        if node.iffalse is None:
            exits.append((g, (node.cond, False)))
        else:
            e2, x2 = self.build_stmt(node.iffalse)
            if e2 is None:
                exits.append((g, (node.cond, False)))
            else:
                self.edge(g, e2, (node.cond, False))
                exits += x2
        return g, exits

    def build_while(self, node):
        g = self.new_node("guard", expr=node.cond, line=_line(node))
        after = self.new_node("skip", line=_line(node))
        self.edge(g, after, (node.cond, False))
        self.break_stack.append(after)
        self.continue_stack.append(g)
        eb, xb = self.build_stmt(node.stmt)
        self.break_stack.pop()
        self.continue_stack.pop()
        self.edge(g, eb, (node.cond, True))
        self.connect(xb, g)
        return g, [(after, None)]

    def build_for(self, node):
        line = _line(node)
        init_entry, init_exits = None, []
        if node.init is not None:
            if isinstance(node.init, c_ast.DeclList):
                init_entry, init_exits = self.build_block(node.init.decls, line)
            else:
                init_entry, init_exits = self.build_expr_stmt(node.init, line)
        cond = node.cond if node.cond is not None else c_ast.Constant(type="int", value="1")
        g = self.new_node("guard", expr=cond, line=line)
        if init_entry is None:
            entry = g
        else:
            entry = init_entry
            self.connect(init_exits, g)
        after = self.new_node("skip", line=line)
        self.edge(g, after, (cond, False))
        if node.next is not None:
            step_entry, step_exits = self.build_expr_stmt(node.next, line)
            cont_target = step_entry
            has_step = True
        else:
            step_entry, step_exits = None, []
            cont_target = g
            has_step = False
        self.break_stack.append(after)
        self.continue_stack.append(cont_target)
        body_entry, body_exits = self.build_stmt(node.stmt)
        self.break_stack.pop()
        self.continue_stack.pop()
        self.edge(g, body_entry, (cond, True))
        if has_step:
            self.connect(body_exits, step_entry)
            for (u, _c) in step_exits:
                self.edge(u, g)
        else:
            self.connect(body_exits, g)
        return entry, [(after, None)]

    def build_dowhile(self, node):
        line = _line(node)
        g = self.new_node("guard", expr=node.cond, line=line)
        after = self.new_node("skip", line=line)
        self.break_stack.append(after)
        self.continue_stack.append(g)
        body_entry, body_exits = self.build_stmt(node.stmt)
        self.break_stack.pop()
        self.continue_stack.pop()
        self.connect(body_exits, g)
        self.edge(g, body_entry, (node.cond, True))
        self.edge(g, after, (node.cond, False))
        return body_entry, [(after, None)]


def _walk(node):
    """Yield every AST node below `node` (including itself)."""
    yield node
    for _name, child in node.children():
        yield from _walk(child)


def _collect(cfg_body, params):
    vars_: list[str] = list(params)
    arrays: dict[str, int] = {}
    consts: list[int] = []

    def handle_decl(d: c_ast.Decl):
        if isinstance(d.type, c_ast.ArrayDecl):
            dim = d.type.dim
            if isinstance(dim, c_ast.Constant):
                arrays[d.name] = parse_int(dim.value)
            else:
                raise Unsupported("array %s needs a constant size" % d.name)
        else:
            if d.name not in vars_:
                vars_.append(d.name)

    for n in _walk(cfg_body):
        if isinstance(n, c_ast.Decl):
            handle_decl(n)
        elif isinstance(n, c_ast.Constant):
            if n.type in ("int", "long", "unsigned int", "unsigned long"):
                consts.append(parse_int(n.value))
    return vars_, arrays, consts


def strip_comments(src: str) -> str:
    """Remove // and /* */ comments and preprocessor lines while keeping
    every newline, so that line numbers in pycparser coords stay correct."""
    out = []
    i, n = 0, len(src)
    while i < n:
        c = src[i]
        if c == "/" and i + 1 < n and src[i + 1] == "/":
            j = src.find("\n", i)
            if j == -1:
                j = n
            out.append(" " * (j - i))
            i = j
        elif c == "/" and i + 1 < n and src[i + 1] == "*":
            j = src.find("*/", i + 2)
            j = n - 2 if j == -1 else j
            seg = src[i:j + 2]
            out.append("".join("\n" if ch == "\n" else " " for ch in seg))
            i = j + 2
        elif c == "#" and (i == 0 or src[i - 1] == "\n"):
            j = src.find("\n", i)
            if j == -1:
                j = n
            out.append(" " * (j - i))
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out)


def build_cfg(source: str, filename: str = "<input>", entry: str = "main") -> CFG:
    try:
        ast = c_parser.CParser().parse(strip_comments(source), filename)
    except Exception as e:  # pycparser raises ParseError
        raise Unsupported("parse error: %s" % e)
    funcs = [n for n in ast.ext if isinstance(n, c_ast.FuncDef)]
    if not funcs:
        raise Unsupported("no function definitions found")
    target = None
    for f in funcs:
        if f.decl.name == entry:
            target = f
            break
    if target is None:
        raise Unsupported("entry function %r not found" % entry)

    fdecl = target.decl.type
    params: list[str] = []
    if isinstance(fdecl, c_ast.FuncDecl) and fdecl.args is not None:
        for p in (fdecl.args.params or []):
            if isinstance(p, c_ast.Decl):
                if isinstance(p.type, c_ast.ArrayDecl):
                    raise Unsupported("array parameters are not supported")
                params.append(p.name)

    body = target.body
    vars_, arrays, consts = _collect(body, params)

    b = _Builder()
    entry_node, _exits = b.build_block(body.block_items or [], _line(body))
    return CFG(nodes=b.nodes, succs=b.succs, entry=entry_node, params=params,
               vars=vars_, arrays=arrays, constants=consts,
               filename=filename, func_name=entry)
