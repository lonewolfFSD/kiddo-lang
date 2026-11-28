"""Stack-Based Bytecode Virtual Machine (VM) for KIDDO v1.0."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from kiddo.compiler.bytecode import CodeChunk, OpCode, load_kidc
from kiddo.compiler.codegen import compile_source
from kiddo.environment import Environment
from kiddo.errors import (
    KiddoArgumentError,
    KiddoError,
    KiddoIndexError,
    KiddoMathError,
    KiddoNameError,
    KiddoRuntimeError,
    KiddoTypeError,
    StackFrame,
    suggest_identifier,
)
from kiddo.interpreter import MAX_CALL_DEPTH, Interpreter
from kiddo.py_bridge import (
    KiddoPyCallable,
    KiddoPyObject,
    invoke_py_callable,
    is_python_module_available,
    kiddo_to_py,
    load_python_module,
    py_to_kiddo,
    set_py_member,
)
from kiddo.runtime import (
    KiddoBlueprint,
    KiddoBuiltin,
    KiddoFunction,
    KiddoInstance,
    KiddoModule,
    VMFunction,
    format_value,
    is_number,
    is_truthy,
    kiddo_type_name,
    normalize_number,
)
from kiddo.tokens import SourceSpan


@dataclass
class _VMIterator:
    items: list[Any]
    is_map: bool
    index: int = 0


@dataclass
class VMFrame:
    """Single activation record on the KIDDO Virtual Machine call stack."""
    chunk: CodeChunk
    root_functions: list[CodeChunk]
    env: Environment
    ip: int = 0
    stack: list[Any] = field(default_factory=list)
    current_stack: list[Any] = field(default_factory=list)
    try_stack: list[tuple[int, int, int]] = field(default_factory=list)  # (catch_ip, stack_len, cur_len)
    bound_me: Optional[KiddoInstance] = None


class VirtualMachine(Interpreter):
    """
    Executes compiled KIDDO `CodeChunk`s on a fast stack-based bytecode engine.
    Inherits runtime operator/method/stdlib helpers from `Interpreter` so 100% of
    KIDDO's built-ins, OOP blueprints, and standard modules behave identically.
    """

    def __init__(
        self,
        output_fn: Optional[Callable[[str], None]] = None,
        input_fn: Optional[Callable[[str], str]] = None,
        trace: bool = False,
        base_dir: Optional[Path] = None,
        optimize: bool = True,
    ) -> None:
        super().__init__(output_fn=output_fn, input_fn=input_fn, trace=trace, base_dir=base_dir)
        self.optimize = optimize
        self.stop_check: Optional[Callable[[], bool]] = None

    def run_source(self, source: str, filename: str = "<stdin>") -> Any:
        self.sources[filename] = source
        chunk, _, _ = compile_source(source, filename=filename, optimize=self.optimize)
        return self.execute_chunk(chunk)

    def run_kidc_file(self, path: str | Path) -> Any:
        chunk = load_kidc(path)
        return self.execute_chunk(chunk)

    def execute_chunk(self, chunk: CodeChunk, env: Optional[Environment] = None) -> Any:
        if chunk.source_lines and chunk.filename not in self.sources:
            self.sources[chunk.filename] = "\n".join(chunk.source_lines)
        target_env = env if env is not None else self.globals
        frame = VMFrame(
            chunk=chunk,
            root_functions=chunk.functions,
            env=target_env,
        )
        return self._run_frame(frame)

    def _span_at(self, chunk: CodeChunk, ip: int) -> SourceSpan:
        idx = min(max(0, ip), len(chunk.lines) - 1) if chunk.lines else 0
        line = chunk.lines[idx] if chunk.lines else 1
        return SourceSpan(filename=chunk.filename, line=line, col=1, length=1)

    # ========================================================================
    # Bytecode Dispatch Loop
    # ========================================================================

    def _run_frame(self, frame: VMFrame) -> Any:
        chunk = frame.chunk
        ins_list = chunk.instructions
        consts = chunk.constants
        stack = frame.stack
        env = frame.env
        n_ins = len(ins_list)

        while frame.ip < n_ins:
            ip = frame.ip
            op_num, arg = ins_list[ip]
            frame.ip = ip + 1

            if self.trace:
                op_name = OpCode(op_num).name
                ln = chunk.lines[ip] if ip < len(chunk.lines) else 1
                self.output_fn(f"[VM {chunk.filename}:{ln} @{ip:04d}] {op_name} ({arg}) | stack={len(stack)}")

            try:
                if op_num == OpCode.LOAD_CONST:
                    val = consts[arg]
                    stack.append(normalize_number(val) if is_number(val) else val)

                elif op_num == OpCode.POP:
                    stack.pop()

                elif op_num == OpCode.DUP:
                    stack.append(stack[-1])

                elif op_num == OpCode.DUP2:
                    stack.append(stack[-2])
                    stack.append(stack[-2])

                elif op_num == OpCode.LOAD_VAR:
                    name = consts[arg]
                    stack.append(env.get(name, self._span_at(chunk, ip)))

                elif op_num == OpCode.STORE_VAR:
                    name = consts[arg]
                    env.assign(name, stack.pop())

                elif op_num == OpCode.PUSH_CURRENT:
                    frame.current_stack.append(stack.pop())

                elif op_num == OpCode.SET_CURRENT:
                    frame.current_stack[-1] = stack.pop()

                elif op_num == OpCode.LOAD_CURRENT:
                    if not frame.current_stack:
                        raise KiddoNameError(
                            "'current' can only be used inside a 'repeat' loop.",
                            span=self._span_at(chunk, ip),
                            hint="Use 'current' inside 'repeat 5 times:' or 'repeat 1 to 10:'.",
                        )
                    stack.append(frame.current_stack[-1])

                elif op_num == OpCode.POP_CURRENT:
                    if frame.current_stack:
                        frame.current_stack.pop()

                elif op_num == OpCode.LOAD_ME:
                    if frame.bound_me is None:
                        raise KiddoNameError(
                            "'me' can only be used inside a 'blueprint' method.",
                            span=self._span_at(chunk, ip),
                            hint="Define methods inside 'blueprint Name:' to access 'me'.",
                        )
                    stack.append(frame.bound_me)

                elif op_num == OpCode.BUILD_LIST:
                    if arg == 0:
                        stack.append([])
                    else:
                        elems = stack[-arg:]
                        del stack[-arg:]
                        stack.append(elems)

                elif op_num == OpCode.BUILD_MAP:
                    mp: dict[Any, Any] = {}
                    if arg > 0:
                        span = self._span_at(chunk, ip)
                        raw_items = stack[-(arg * 2) :]
                        del stack[-(arg * 2) :]
                        for idx in range(0, len(raw_items), 2):
                            k = raw_items[idx]
                            v = raw_items[idx + 1]
                            self._validate_map_key(k, span)
                            mp[k] = v
                    stack.append(mp)

                elif op_num == OpCode.UNPACK_SEQ:
                    seq = stack.pop()
                    span = self._span_at(chunk, ip)
                    if not isinstance(seq, (list, str)):
                        raise KiddoTypeError(
                            f"Cannot unpack {kiddo_type_name(seq)} into {arg} variables.",
                            span=span,
                            hint="Right side of 'a, b = ...' must be a List (or Text) with matching length.",
                        )
                    if len(seq) != arg:
                        raise KiddoRuntimeError(
                            f"Expected {arg} values to unpack, but got {len(seq)}.",
                            span=span,
                        )
                    for item in reversed(seq):
                        stack.append(item)

                elif op_num == OpCode.FORMAT_VAL:
                    stack.append(format_value(stack.pop()))

                elif op_num == OpCode.CONCAT_STR:
                    if arg == 0:
                        stack.append("")
                    else:
                        parts = stack[-arg:]
                        del stack[-arg:]
                        stack.append("".join(parts))

                elif op_num == OpCode.INDEX_GET:
                    idx = stack.pop()
                    target = stack.pop()
                    stack.append(self._eval_index(target, idx, self._span_at(chunk, ip)))

                elif op_num == OpCode.INDEX_SET:
                    val = stack.pop()
                    idx = stack.pop()
                    container = stack.pop()
                    span = self._span_at(chunk, ip)
                    if isinstance(container, list):
                        i = self._resolve_list_index(container, idx, span)
                        container[i] = val
                    elif isinstance(container, dict):
                        self._validate_map_key(idx, span)
                        container[idx] = val
                    elif isinstance(container, KiddoPyObject):
                        try:
                            container.obj[kiddo_to_py(idx, runtime=self, span=span)] = kiddo_to_py(val, runtime=self, span=span)
                        except Exception as exc:
                            raise KiddoRuntimeError(f"Python index assignment failed: {exc}", span=span) from exc
                    else:
                        raise KiddoTypeError(
                            f"Cannot assign by index on {kiddo_type_name(container)}.",
                            span=span,
                        )

                elif op_num == OpCode.SLICE_GET:
                    end_v = stack.pop()
                    start_v = stack.pop()
                    target = stack.pop()
                    stack.append(self._eval_slice(target, start_v, end_v, self._span_at(chunk, ip)))

                elif op_num == OpCode.MEMBER_GET:
                    member = consts[arg]
                    target = stack.pop()
                    stack.append(self._eval_member(target, member, self._span_at(chunk, ip)))

                elif op_num == OpCode.MEMBER_SET:
                    member = consts[arg]
                    val = stack.pop()
                    obj = stack.pop()
                    if isinstance(obj, KiddoInstance):
                        obj.fields[member] = val
                    elif isinstance(obj, dict):
                        obj[member] = val
                    elif isinstance(obj, KiddoPyObject):
                        set_py_member(obj, member, val, self, self._span_at(chunk, ip))
                    else:
                        raise KiddoTypeError(
                            f"Cannot set property '.{member}' on {kiddo_type_name(obj)}.",
                            span=self._span_at(chunk, ip),
                        )

                elif op_num == OpCode.UNARY_OP:
                    uop = consts[arg]
                    val = stack.pop()
                    if uop == "not":
                        stack.append(not is_truthy(val))
                    elif uop == "bool":
                        stack.append(is_truthy(val))
                    elif uop == "-":
                        if not is_number(val):
                            raise KiddoTypeError(
                                f"Unary '-' requires a Number, got {kiddo_type_name(val)}.",
                                span=self._span_at(chunk, ip),
                            )
                        stack.append(normalize_number(-val, self._span_at(chunk, ip)))
                    else:
                        raise KiddoRuntimeError(f"Unknown unary op '{uop}'.", span=self._span_at(chunk, ip))

                elif op_num == OpCode.BINARY_OP:
                    bop = consts[arg]
                    right = stack.pop()
                    left = stack.pop()
                    stack.append(self._apply_binary_op(bop, left, right, self._span_at(chunk, ip)))

                elif op_num == OpCode.JUMP:
                    if arg <= ip and self.stop_check is not None and self.stop_check():
                        raise RuntimeError("__KIDDO_VM_STOPPED__")
                    frame.ip = arg

                elif op_num == OpCode.JUMP_IF_FALSE:
                    if not is_truthy(stack.pop()):
                        frame.ip = arg

                elif op_num == OpCode.JUMP_IF_TRUE:
                    if is_truthy(stack.pop()):
                        frame.ip = arg

                elif op_num == OpCode.VALIDATE_TIMES:
                    cnt = stack.pop()
                    if not is_number(cnt) or (isinstance(cnt, float) and not cnt.is_integer()):
                        raise KiddoTypeError(
                            f"'repeat ... times' requires a whole Number, got {kiddo_type_name(cnt)}.",
                            span=self._span_at(chunk, ip),
                        )
                    stack.append(int(cnt))

                elif op_num == OpCode.PREPARE_RANGE:
                    step_v = stack.pop()
                    end_v = stack.pop()
                    start_v = stack.pop()
                    span = self._span_at(chunk, ip)
                    for lbl, v in (("start", start_v), ("end", end_v), ("step", step_v)):
                        if not is_number(v):
                            raise KiddoTypeError(f"Range {lbl} must be a Number, got {kiddo_type_name(v)}.", span=span)
                    if step_v == 0:
                        raise KiddoMathError("Loop 'step' cannot be 0.", span=span)
                    # Push (step, end, start) so top-of-stack pops start -> end -> step
                    stack.append(normalize_number(step_v, span))
                    stack.append(normalize_number(end_v, span))
                    stack.append(normalize_number(start_v, span))

                elif op_num == OpCode.RANGE_CHECK:
                    step_v = stack.pop()
                    end_v = stack.pop()
                    cur_v = stack.pop()
                    stack.append((cur_v <= end_v) if step_v > 0 else (cur_v >= end_v))

                elif op_num == OpCode.MAKE_ITER:
                    col = stack.pop()
                    if isinstance(col, dict):
                        stack.append(_VMIterator(items=list(col.items()), is_map=True))
                    elif isinstance(col, (list, str)):
                        stack.append(_VMIterator(items=list(col), is_map=False))
                    elif isinstance(col, KiddoPyObject):
                        try:
                            stack.append(_VMIterator(items=[py_to_kiddo(el) for el in col.obj], is_map=False))
                        except TypeError as exc:
                            raise KiddoTypeError(
                                f"Python object '{col.py_type_name}' is not iterable in 'repeat each'.",
                                span=self._span_at(chunk, ip),
                            ) from exc
                    else:
                        raise KiddoTypeError(
                            f"Cannot iterate over {kiddo_type_name(col)} in 'repeat each'.",
                            span=self._span_at(chunk, ip),
                        )

                elif op_num == OpCode.ITER_NEXT:
                    end_ip, two_vars = consts[arg]
                    it: _VMIterator = stack.pop()
                    if it.index >= len(it.items):
                        frame.ip = end_ip
                    else:
                        entry = it.items[it.index]
                        it.index += 1
                        if frame.current_stack:
                            frame.current_stack[-1] = it.index
                        if two_vars:
                            if it.is_map:
                                stack.append(entry[0])
                                stack.append(entry[1])
                            else:
                                stack.append(it.index - 1)
                                stack.append(entry)
                        else:
                            stack.append(entry[0] if it.is_map else entry)

                elif op_num == OpCode.MAKE_FUNC:
                    fn_idx, default_count = consts[arg]
                    defaults = stack[-default_count:] if default_count > 0 else []
                    if default_count > 0:
                        del stack[-default_count:]
                    fn_chunk = frame.root_functions[fn_idx]
                    stack.append(
                        VMFunction(
                            name=fn_chunk.name,
                            chunk=fn_chunk,
                            root_functions=frame.root_functions,
                            defaults=defaults,
                            closure=env,
                        )
                    )

                elif op_num == OpCode.MAKE_BLUEPRINT:
                    bp_name, has_parent, method_names = consts[arg]
                    m_count = len(method_names)
                    fn_objs = stack[-m_count:] if m_count > 0 else []
                    if m_count > 0:
                        del stack[-m_count:]
                    parent_val = stack.pop()
                    parent_bp: Optional[KiddoBlueprint] = None
                    if has_parent:
                        if not isinstance(parent_val, KiddoBlueprint):
                            raise KiddoTypeError(
                                f"Parent of blueprint '{bp_name}' is not a blueprint.",
                                span=self._span_at(chunk, ip),
                            )
                        parent_bp = parent_val
                    methods_dict = {mname: fn_obj for mname, fn_obj in zip(method_names, fn_objs)}
                    stack.append(KiddoBlueprint(name=bp_name, parent=parent_bp, methods=methods_dict))  # type: ignore[arg-type]

                elif op_num == OpCode.CALL:
                    pos_count, kw_names = consts[arg]
                    total_args = pos_count + len(kw_names)
                    raw_args = stack[-total_args:] if total_args > 0 else []
                    if total_args > 0:
                        del stack[-total_args:]
                    callee = stack.pop()
                    pos_args = raw_args[:pos_count]
                    kw_args = {k: v for k, v in zip(kw_names, raw_args[pos_count:])}
                    res = self.call_value(callee, pos_args, kw_args, self._span_at(chunk, ip))
                    stack.append(res)

                elif op_num == OpCode.RETURN:
                    return stack.pop() if stack else None

                elif op_num == OpCode.SETUP_TRY:
                    frame.try_stack.append((arg, len(stack), len(frame.current_stack)))

                elif op_num == OpCode.POP_TRY:
                    if frame.try_stack:
                        frame.try_stack.pop()

                elif op_num == OpCode.FAIL:
                    msg = stack.pop()
                    raise KiddoRuntimeError(format_value(msg), span=self._span_at(chunk, ip))

                elif op_num == OpCode.UNWRAP_ERR_MSG:
                    err_obj = stack.pop()
                    stack.append(err_obj.message if isinstance(err_obj, KiddoError) else format_value(err_obj))

                elif op_num == OpCode.RETHROW:
                    err_obj = stack.pop()
                    if isinstance(err_obj, KiddoError):
                        raise err_obj
                    raise KiddoRuntimeError(format_value(err_obj), span=self._span_at(chunk, ip))

                elif op_num == OpCode.IMPORT_USE:
                    mod_spec, is_path, alias = consts[arg]
                    mod, default_name = self._resolve_vm_module(mod_spec, is_path, self._span_at(chunk, ip))
                    env.define(alias or default_name, mod)

                elif op_num == OpCode.IMPORT_FROM:
                    mod_spec, is_path, items, import_all = consts[arg]
                    span = self._span_at(chunk, ip)
                    mod, _ = self._resolve_vm_module(mod_spec, is_path, span)
                    if import_all:
                        for k, v in mod.exports.items():
                            if not k.startswith("_"):
                                env.define(k, v)
                    else:
                        for sym_name, alias in items:
                            if sym_name not in mod.exports:
                                raise KiddoNameError(
                                    f"Module '{mod.name}' has no export named '{sym_name}'.",
                                    span=span,
                                    hint=suggest_identifier(sym_name, mod.exports.keys()),
                                )
                            env.define(alias or sym_name, mod.exports[sym_name])

                else:
                    raise KiddoRuntimeError(f"Unknown bytecode opcode {op_num}.", span=self._span_at(chunk, ip))

            except KiddoError as err:
                if err.span is None:
                    err.span = self._span_at(chunk, ip)
                self._attach_stack(err)
                if frame.try_stack:
                    catch_ip, saved_stack_len, saved_cur_len = frame.try_stack.pop()
                    del stack[saved_stack_len:]
                    del frame.current_stack[saved_cur_len:]
                    self.last_error_info = {
                        "kind": err.kind,
                        "message": err.message,
                        "line": err.span.line if err.span else 0,
                        "file": err.span.filename if err.span else chunk.filename,
                    }
                    stack.append(err)
                    frame.ip = catch_ip
                else:
                    raise

        return None

    # ========================================================================
    # VM Function, Blueprint & Module Dispatch
    # ========================================================================

    def call_value(
        self,
        callee: Any,
        pos_args: list[Any],
        kw_args: dict[str, Any],
        span: SourceSpan,
    ) -> Any:
        if len(self._call_stack) >= MAX_CALL_DEPTH:
            raise KiddoRuntimeError(
                f"Maximum recursion depth ({MAX_CALL_DEPTH}) exceeded.",
                span=span,
                hint="Make sure your recursive function has a base case that stops calling itself!",
            )

        if isinstance(callee, VMFunction):
            return self._invoke_vm_function(callee, pos_args, kw_args, span)

        if isinstance(callee, KiddoBlueprint):
            instance = KiddoInstance(blueprint=callee)
            setup_fn = callee.find_method("setup")
            if setup_fn is not None:
                bound = setup_fn.bind(instance)
                self.call_value(bound, pos_args, kw_args, span)
            elif pos_args or kw_args:
                raise KiddoArgumentError(
                    f"Blueprint '{callee.name}' takes no setup arguments (no 'define setup(...):' method found).",
                    span=span,
                )
            return instance

        if isinstance(callee, KiddoPyCallable):
            self._call_stack.append(StackFrame(callee.name, span))
            try:
                return invoke_py_callable(callee, pos_args, kw_args, self, span)
            finally:
                self._call_stack.pop()

        if isinstance(callee, (KiddoBuiltin, KiddoFunction)):
            return super().call_value(callee, pos_args, kw_args, span)

        raise KiddoTypeError(
            f"'{format_value(callee)}' ({kiddo_type_name(callee)}) is not a callable function or blueprint.",
            span=span,
        )

    def _invoke_vm_function(
        self,
        fn: VMFunction,
        pos_args: list[Any],
        kw_args: dict[str, Any],
        span: SourceSpan,
    ) -> Any:
        params = fn.chunk.params  # list[(name, has_default, variadic)]
        has_variadic = bool(params and params[-1][2])
        fixed_params = params[:-1] if has_variadic else params
        var_param = params[-1] if has_variadic else None

        if not has_variadic and len(pos_args) > len(fixed_params):
            raise KiddoArgumentError(
                f"Function '{fn.name}' expects at most {len(fixed_params)} argument(s), but got {len(pos_args)}.",
                span=span,
            )

        call_env = Environment(parent=fn.closure)
        bound: dict[str, Any] = {}

        for idx, val in enumerate(pos_args[: len(fixed_params)]):
            bound[fixed_params[idx][0]] = val

        extra_variadic = list(pos_args[len(fixed_params) :]) if has_variadic else []
        fixed_names = [p[0] for p in fixed_params]

        for k, v in kw_args.items():
            if k not in fixed_names:
                raise KiddoArgumentError(
                    f"Function '{fn.name}' has no parameter named '{k}'.",
                    span=span,
                    hint=suggest_identifier(k, fixed_names),
                )
            if k in bound:
                raise KiddoArgumentError(
                    f"Parameter '{k}' in '{fn.name}' received both positional and named values.",
                    span=span,
                )
            bound[k] = v

        # Map defaults to the trailing parameters with `has_default == True`
        default_iter = iter(fn.defaults)
        missing: list[str] = []
        for p_name, has_def, _ in fixed_params:
            def_val = next(default_iter) if has_def else None
            if p_name in bound:
                call_env.define(p_name, bound[p_name])
            elif has_def:
                call_env.define(p_name, def_val)
            else:
                missing.append(p_name)

        if var_param is not None:
            call_env.define(var_param[0], extra_variadic)

        if missing:
            missing_list = ", ".join(f"'{m}'" for m in missing)
            raise KiddoArgumentError(
                f"Function '{fn.name}' is missing required argument(s): {missing_list}.",
                span=span,
            )

        sub_frame = VMFrame(
            chunk=fn.chunk,
            root_functions=fn.root_functions,
            env=call_env,
            bound_me=fn.bound_me,
        )
        self._call_stack.append(StackFrame(fn.name, span))
        try:
            return self._run_frame(sub_frame)
        except RecursionError as exc:
            raise self._attach_stack(
                KiddoRuntimeError("Maximum recursion depth exceeded.", span=span)
            ) from exc
        finally:
            self._call_stack.pop()

    def _resolve_vm_module(self, module_spec: str, is_path: bool, span: SourceSpan) -> tuple[KiddoModule, str]:
        from kiddo.stdlib import AVAILABLE_MODULES, load_builtin_module

        if module_spec.startswith("py:"):
            return load_python_module(module_spec, span)

        if not is_path and module_spec in AVAILABLE_MODULES:
            return load_builtin_module(module_spec, self, span), module_spec

        cur_file = Path(span.filename)
        cur_dir = cur_file.parent if cur_file.exists() else self.base_dir
        search_dirs = [cur_dir, self.base_dir, self.base_dir / "lib", self.base_dir / "packages"]

        target_path: Optional[Path] = None
        for d in search_dirs:
            for cand in (d / module_spec, d / f"{module_spec}.kid", d / f"{module_spec}.kidc"):
                if cand.exists() and cand.is_file():
                    target_path = cand.resolve()
                    break
            if target_path is not None:
                break

        if target_path is None:
            from kiddo.devtools.pkg import find_installed_package_entry
            target_path = find_installed_package_entry(module_spec, [cur_dir, self.base_dir])

        if target_path is None:
            if is_python_module_available(module_spec):
                return load_python_module(module_spec, span)
            if not is_path:
                load_builtin_module(module_spec, self, span)
            raise KiddoRuntimeError(
                f"Cannot find KIDDO module '{module_spec}'.",
                span=span,
                hint="Make sure the '.kid' file exists, or use 'py:<module>' for a Python library.",
            )

        cache_key = f"vm:{target_path}"
        if cache_key in self._loading_modules:
            raise KiddoRuntimeError(
                f"Circular import detected while loading '{target_path.name}'.",
                span=span,
            )

        if cache_key not in self._module_cache:
            self._loading_modules.add(cache_key)
            try:
                mod_env = Environment(parent=self.globals, is_root=True)
                if target_path.suffix == ".kidc":
                    mod_chunk = load_kidc(target_path)
                else:
                    src = target_path.read_text(encoding="utf-8")
                    self.sources[str(target_path)] = src
                    mod_chunk, _, _ = compile_source(src, str(target_path), optimize=self.optimize)
                self.execute_chunk(mod_chunk, env=mod_env)
                self._module_cache[cache_key] = KiddoModule(name=target_path.stem, exports=dict(mod_env.values))
            finally:
                self._loading_modules.discard(cache_key)

        return self._module_cache[cache_key], target_path.stem
