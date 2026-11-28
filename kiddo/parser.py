"""Recursive-Descent Parser for KIDDO v1.0 producing a typed AST."""

from __future__ import annotations

from typing import Optional

from kiddo import ast_nodes as ast
from kiddo.errors import BEGINNER_ALIAS_HINTS, KiddoSyntaxError
from kiddo.lexer import Lexer
from kiddo.tokens import ASSIGNMENT_TOKENS, KEYWORDS, SourceSpan, Token, TokenType

EXPRESSION_START_TOKENS = {
    TokenType.NUMBER,
    TokenType.STRING,
    TokenType.FSTRING,
    TokenType.IDENT,
    TokenType.TRUE,
    TokenType.FALSE,
    TokenType.NOTHING,
    TokenType.CURRENT,
    TokenType.ME,
    TokenType.LPAREN,
    TokenType.LBRACKET,
    TokenType.LBRACE,
    TokenType.MINUS,
    TokenType.NOT,
    TokenType.DEFINE,
}


class Parser:
    """Parses a token stream into a `Program` AST."""

    def __init__(self, tokens: list[Token], filename: str = "<stdin>") -> None:
        self.tokens = tokens
        self.filename = filename
        self.pos = 0

    @classmethod
    def from_source(cls, source: str, filename: str = "<stdin>") -> "Parser":
        tokens = Lexer(source, filename).tokenize()
        return cls(tokens, filename)

    def _cur(self) -> Token:
        return self.tokens[self.pos]

    def _peek(self, offset: int = 1) -> Token:
        idx = min(self.pos + offset, len(self.tokens) - 1)
        return self.tokens[idx]

    def _at(self, *types: TokenType) -> bool:
        return self._cur().type in types

    def _advance(self) -> Token:
        tok = self.tokens[self.pos]
        if self.pos < len(self.tokens) - 1:
            self.pos += 1
        return tok

    def _match(self, *types: TokenType) -> Optional[Token]:
        if self._cur().type in types:
            return self._advance()
        return None

    def _expect(self, tok_type: TokenType, message: str, hint: Optional[str] = None) -> Token:
        if self._cur().type == tok_type:
            return self._advance()
        tok = self._cur()
        raise KiddoSyntaxError(message, tok.span(self.filename), hint=hint)

    def _skip_newlines(self) -> None:
        while self._at(TokenType.NEWLINE):
            self._advance()

    # ========================================================================
    # Top-level & Statements
    # ========================================================================

    def parse_program(self) -> ast.Program:
        start_span = self._cur().span(self.filename)
        stmts: list[ast.Stmt] = []
        self._skip_newlines()
        while not self._at(TokenType.EOF):
            stmts.append(self.parse_statement())
            self._skip_newlines()
        return ast.Program(span=start_span, statements=stmts)

    def parse_statement(self) -> ast.Stmt:
        tok = self._cur()

        # Helpful detection of common keywords from Python/JS/C
        if tok.type == TokenType.IDENT and tok.value in ("def", "func", "function", "elif", "class", "import", "break", "continue"):
            # Only intercept when used like a statement header (not variable assignment like `class = 1`)
            if self._peek().type not in ASSIGNMENT_TOKENS and not (tok.value in ("break", "continue") and self._peek().type == TokenType.LPAREN):
                raise KiddoSyntaxError(
                    f"Unknown keyword '{tok.value}'.",
                    tok.span(self.filename),
                    hint=BEGINNER_ALIAS_HINTS.get(tok.value),
                )

        # Compound statements
        if tok.type == TokenType.IF:
            return self._parse_if()
        if tok.type == TokenType.CHOOSE:
            return self._parse_choose()
        if tok.type == TokenType.REPEAT:
            return self._parse_repeat()
        if tok.type == TokenType.DEFINE and self._peek().type != TokenType.LPAREN:
            return self._parse_func_def()
        if tok.type == TokenType.BLUEPRINT:
            return self._parse_blueprint()
        if tok.type == TokenType.TRY:
            return self._parse_try()

        # Simple statements (must end with NEWLINE or EOF)
        stmt = self._parse_simple_statement()
        if not self._at(TokenType.EOF, TokenType.DEDENT):
            if self._cur().type != TokenType.NEWLINE:
                extra = self._cur()
                # Detect missing parentheses on calls, e.g. `show "Hello"`
                if isinstance(stmt, ast.ExprStmt) and isinstance(stmt.expr, ast.Identifier) and extra.type in EXPRESSION_START_TOKENS:
                    fn_name = stmt.expr.name
                    raise KiddoSyntaxError(
                        f"Missing parentheses when calling '{fn_name}'.",
                        extra.span(self.filename),
                        hint=f"In KIDDO, all function calls use parentheses, e.g., {fn_name}(...).",
                    )
                raise KiddoSyntaxError(
                    f"Unexpected '{extra.value or extra.type.name}' after statement.",
                    extra.span(self.filename),
                    hint="Put only one statement per line, or check for a missing operator.",
                )
            self._advance()
        return stmt

    def _parse_simple_statement(self) -> ast.Stmt:
        tok = self._cur()

        if tok.type == TokenType.USE:
            return self._parse_use()
        if tok.type == TokenType.FROM:
            return self._parse_from_use()
        if tok.type == TokenType.RETURN:
            self._advance()
            if self._at(TokenType.NEWLINE, TokenType.EOF, TokenType.DEDENT):
                return ast.ReturnStmt(span=tok.span(self.filename), value=None)
            return ast.ReturnStmt(span=tok.span(self.filename), value=self.parse_expression())
        if tok.type == TokenType.FAIL:
            self._advance()
            msg_expr = self.parse_expression()
            return ast.FailStmt(span=tok.span(self.filename), message=msg_expr)
        if tok.type == TokenType.STOP:
            self._advance()
            return ast.StopStmt(span=tok.span(self.filename))
        if tok.type == TokenType.SKIP:
            self._advance()
            return ast.SkipStmt(span=tok.span(self.filename))

        first_expr = self.parse_expression()

        # Multi-target unpacking: `a, b = expr`
        if self._at(TokenType.COMMA):
            targets = [first_expr]
            while self._match(TokenType.COMMA):
                targets.append(self.parse_expression())
            eq_tok = self._expect(
                TokenType.ASSIGN,
                "Expected '=' after multiple assignment targets.",
                hint="Unpacking multiple variables uses '=', e.g., x, y = [10, 20].",
            )
            for t in targets:
                self._validate_assign_target(t)
            rhs = self.parse_expression()
            return ast.AssignStmt(span=eq_tok.span(self.filename), targets=targets, op="=", value=rhs)

        # Single-target assignment / compound assignment
        if self._cur().type in ASSIGNMENT_TOKENS:
            op_tok = self._advance()
            self._validate_assign_target(first_expr)
            rhs = self.parse_expression()
            return ast.AssignStmt(span=op_tok.span(self.filename), targets=[first_expr], op=op_tok.value, value=rhs)

        return ast.ExprStmt(span=first_expr.span, expr=first_expr)

    def _validate_assign_target(self, target: ast.Expr) -> None:
        if isinstance(target, ast.CurrentExpr):
            raise KiddoSyntaxError(
                "Cannot assign to 'current'.",
                target.span,
                hint="'current' is automatically updated by 'repeat' loops.",
            )
        if isinstance(target, ast.MeExpr):
            raise KiddoSyntaxError(
                "Cannot reassign 'me' directly.",
                target.span,
                hint="Assign to a property on 'me' instead, e.g., me.name = \"Alex\".",
            )
        if not isinstance(target, (ast.Identifier, ast.IndexExpr, ast.MemberExpr)):
            raise KiddoSyntaxError(
                "Invalid assignment target on the left side of '='.",
                target.span,
                hint="You can assign to a variable (x = 1), list/map item (items[0] = 1), or property (obj.x = 1).",
            )

    def _parse_use(self) -> ast.UseStmt:
        use_tok = self._advance()  # USE
        if self._at(TokenType.IDENT):
            mod_tok = self._advance()
            mod_name = mod_tok.value
            is_path = False
        elif self._at(TokenType.STRING):
            mod_tok = self._advance()
            mod_name = mod_tok.value
            is_path = True
        else:
            raise KiddoSyntaxError(
                "Expected a module name or file path after 'use'.",
                self._cur().span(self.filename),
                hint="Example: 'use math' or 'use \"helpers.kid\" as helpers'.",
            )
        alias: Optional[str] = None
        if self._match(TokenType.AS):
            alias_tok = self._expect(
                TokenType.IDENT,
                "Expected an alias name after 'as'.",
                hint="Example: use \"helpers.kid\" as helpers",
            )
            alias = alias_tok.value
        return ast.UseStmt(span=use_tok.span(self.filename), module=mod_name, is_path=is_path, alias=alias)

    def _parse_from_use(self) -> ast.FromUseStmt:
        from_tok = self._advance()  # FROM
        if self._at(TokenType.IDENT):
            mod_tok = self._advance()
            mod_name = mod_tok.value
            is_path = False
        elif self._at(TokenType.STRING):
            mod_tok = self._advance()
            mod_name = mod_tok.value
            is_path = True
        else:
            raise KiddoSyntaxError(
                "Expected module name or file path after 'from'.",
                self._cur().span(self.filename),
                hint="Example: from math use sqrt, pi",
            )
        self._expect(
            TokenType.USE,
            "Expected 'use' after module name in 'from ... use ...'.",
            hint="Example: from math use sqrt, pi",
        )
        if self._match(TokenType.STAR):
            return ast.FromUseStmt(
                span=from_tok.span(self.filename),
                module=mod_name,
                is_path=is_path,
                items=[],
                import_all=True,
            )

        items: list[tuple[str, Optional[str]]] = []
        while True:
            sym_tok = self._expect(
                TokenType.IDENT,
                "Expected function or variable name to import after 'use'.",
                hint="Example: from math use sqrt, pi",
            )
            alias: Optional[str] = None
            if self._match(TokenType.AS):
                alias = self._expect(TokenType.IDENT, "Expected alias name after 'as'.").value
            items.append((sym_tok.value, alias))
            if not self._match(TokenType.COMMA):
                break
        return ast.FromUseStmt(
            span=from_tok.span(self.filename),
            module=mod_name,
            is_path=is_path,
            items=items,
            import_all=False,
        )

    # ========================================================================
    # Compound Statements & Blocks
    # ========================================================================

    def _parse_block(self, header_name: str) -> list[ast.Stmt]:
        self._expect(
            TokenType.COLON,
            f"Expected ':' at the end of '{header_name}' header.",
            hint=f"Every '{header_name}' block header ends with a colon ':'.",
        )
        self._expect(
            TokenType.NEWLINE,
            f"Expected a new indented line after '{header_name}:'.",
            hint="Put the body on the next line indented by 4 spaces.",
        )
        self._skip_newlines()
        self._expect(
            TokenType.INDENT,
            f"Expected an indented block (4 spaces) inside '{header_name}'.",
            hint="Indent the lines inside this block by 4 spaces.",
        )
        stmts: list[ast.Stmt] = []
        self._skip_newlines()
        while not self._at(TokenType.DEDENT, TokenType.EOF):
            stmts.append(self.parse_statement())
            self._skip_newlines()
        self._expect(TokenType.DEDENT, f"Expected end of '{header_name}' block.")
        if not stmts:
            raise KiddoSyntaxError(
                f"'{header_name}' block cannot be empty.",
                self._cur().span(self.filename),
                hint="Add at least one indented statement inside the block.",
            )
        return stmts

    def _parse_if(self) -> ast.IfStmt:
        if_tok = self._advance()  # IF
        cond = self.parse_expression()
        body = self._parse_block("if")
        branches = [ast.IfBranch(condition=cond, body=body, span=if_tok.span(self.filename))]
        else_body: Optional[list[ast.Stmt]] = None

        self._skip_newlines()
        while self._at(TokenType.ELSE):
            else_tok = self._advance()
            if self._match(TokenType.IF):
                elif_cond = self.parse_expression()
                elif_body = self._parse_block("else if")
                branches.append(ast.IfBranch(condition=elif_cond, body=elif_body, span=else_tok.span(self.filename)))
                self._skip_newlines()
            else:
                else_body = self._parse_block("else")
                break

        return ast.IfStmt(span=if_tok.span(self.filename), branches=branches, else_body=else_body)

    def _parse_choose(self) -> ast.ChooseStmt:
        choose_tok = self._advance()  # CHOOSE
        subject = self.parse_expression()
        self._expect(
            TokenType.COLON,
            "Expected ':' after 'choose' expression.",
            hint="Example: choose grade:",
        )
        self._expect(TokenType.NEWLINE, "Expected newline after 'choose ...:'.")
        self._skip_newlines()
        self._expect(
            TokenType.INDENT,
            "Expected indented 'when' branches inside 'choose'.",
            hint="Indent each 'when ...:' branch by 4 spaces.",
        )

        branches: list[ast.WhenBranch] = []
        otherwise_body: Optional[list[ast.Stmt]] = None
        self._skip_newlines()

        while self._at(TokenType.WHEN):
            when_tok = self._advance()
            vals = [self.parse_expression()]
            while self._match(TokenType.COMMA):
                vals.append(self.parse_expression())
            w_body = self._parse_block("when")
            branches.append(ast.WhenBranch(values=vals, body=w_body, span=when_tok.span(self.filename)))
            self._skip_newlines()

        if self._at(TokenType.OTHERWISE):
            self._advance()
            otherwise_body = self._parse_block("otherwise")
            self._skip_newlines()

        self._expect(
            TokenType.DEDENT,
            "Expected only 'when' or 'otherwise' branches inside 'choose'.",
            hint="Use 'when value:' for cases and 'otherwise:' for the fallback.",
        )
        if not branches:
            raise KiddoSyntaxError(
                "'choose' must contain at least one 'when' branch.",
                choose_tok.span(self.filename),
                hint="Add 'when <value>:' indented inside 'choose'.",
            )
        return ast.ChooseStmt(
            span=choose_tok.span(self.filename),
            subject=subject,
            branches=branches,
            otherwise_body=otherwise_body,
        )

    def _parse_repeat(self) -> ast.Stmt:
        rep_tok = self._advance()  # REPEAT
        span = rep_tok.span(self.filename)

        # 1. repeat forever:
        if self._match(TokenType.FOREVER):
            body = self._parse_block("repeat forever")
            return ast.RepeatForeverStmt(span=span, body=body)

        # 2. repeat while <cond>:
        if self._match(TokenType.WHILE):
            cond = self.parse_expression()
            body = self._parse_block("repeat while")
            return ast.RepeatWhileStmt(span=span, condition=cond, body=body)

        # 3. repeat each <var1> [, <var2>] in <iterable>:
        if self._match(TokenType.EACH):
            v1_tok = self._expect(
                TokenType.IDENT,
                "Expected a loop variable name after 'repeat each'.",
                hint="Example: repeat each item in items:",
            )
            v2_name: Optional[str] = None
            if self._match(TokenType.COMMA):
                v2_tok = self._expect(
                    TokenType.IDENT,
                    "Expected second variable name after ',' in 'repeat each'.",
                    hint="Example: repeat each key, val in my_map:",
                )
                v2_name = v2_tok.value
            self._expect(
                TokenType.IN,
                "Expected 'in' after loop variable in 'repeat each'.",
                hint="Example: repeat each item in items:",
            )
            iterable = self.parse_expression()
            body = self._parse_block("repeat each")
            return ast.RepeatEachStmt(span=span, var1=v1_tok.value, var2=v2_name, iterable=iterable, body=body)

        # 4 & 5. `repeat N times:` or `repeat A to B [step S] [as name]:`
        first_expr = self.parse_expression()

        if self._match(TokenType.TIMES):
            alias: Optional[str] = None
            if self._match(TokenType.AS):
                alias = self._expect(TokenType.IDENT, "Expected variable name after 'as'.").value
            body = self._parse_block("repeat ... times")
            return ast.RepeatTimesStmt(span=span, count=first_expr, alias=alias, body=body)

        if self._match(TokenType.TO):
            end_expr = self.parse_expression()
            step_expr: Optional[ast.Expr] = None
            alias = None
            if self._match(TokenType.STEP):
                step_expr = self.parse_expression()
            if self._match(TokenType.AS):
                alias = self._expect(TokenType.IDENT, "Expected variable name after 'as'.").value
            body = self._parse_block("repeat ... to ...")
            return ast.RepeatRangeStmt(
                span=span,
                start=first_expr,
                end=end_expr,
                step=step_expr,
                alias=alias,
                body=body,
            )

        raise KiddoSyntaxError(
            "Incomplete 'repeat' loop header.",
            self._cur().span(self.filename),
            hint="Use 'repeat 5 times:', 'repeat 1 to 10:', 'repeat while x > 0:', 'repeat each x in list:', or 'repeat forever:'.",
        )

    def _parse_func_def(self) -> ast.FuncDefStmt:
        def_tok = self._advance()  # DEFINE
        if self._cur().type in KEYWORDS:
            bad = self._cur()
            raise KiddoSyntaxError(
                f"Cannot use reserved keyword '{bad.value}' as a function name.",
                bad.span(self.filename),
                hint="Choose a descriptive non-keyword name for your function.",
            )
        name_tok = self._expect(
            TokenType.IDENT,
            "Expected a function name after 'define'.",
            hint="Example: define greet(name):",
        )
        self._expect(
            TokenType.LPAREN,
            f"Expected '(' after function name '{name_tok.value}'.",
            hint=f"Write 'define {name_tok.value}():' with parentheses.",
        )
        params = self._parse_param_list()
        self._expect(TokenType.RPAREN, "Expected ')' after function parameters.")
        body = self._parse_block(f"define {name_tok.value}")
        return ast.FuncDefStmt(span=def_tok.span(self.filename), name=name_tok.value, params=params, body=body)

    def _parse_param_list(self) -> list[ast.Param]:
        params: list[ast.Param] = []
        seen_default = False
        seen_variadic = False
        if self._at(TokenType.RPAREN):
            return params
        while True:
            if seen_variadic:
                raise KiddoSyntaxError(
                    "Variadic '*args' parameter must be the last parameter.",
                    self._cur().span(self.filename),
                    hint="Place '*items' at the end of the parameter list.",
                )
            is_var = self._match(TokenType.STAR) is not None
            p_tok = self._expect(
                TokenType.IDENT,
                "Expected parameter name.",
                hint="Parameters must be valid variable names separated by commas.",
            )
            if is_var:
                seen_variadic = True
                params.append(ast.Param(name=p_tok.value, default=None, span=p_tok.span(self.filename), variadic=True))
            else:
                default_expr: Optional[ast.Expr] = None
                if self._match(TokenType.ASSIGN):
                    default_expr = self.parse_expression()
                    seen_default = True
                elif seen_default:
                    raise KiddoSyntaxError(
                        f"Parameter '{p_tok.value}' without a default value cannot follow a parameter with a default.",
                        p_tok.span(self.filename),
                        hint="Put required parameters first and optional parameters (with '= default') last.",
                    )
                params.append(ast.Param(name=p_tok.value, default=default_expr, span=p_tok.span(self.filename)))
            if not self._match(TokenType.COMMA):
                break
            if self._at(TokenType.RPAREN):
                break
        return params

    def _parse_blueprint(self) -> ast.BlueprintDefStmt:
        bp_tok = self._advance()  # BLUEPRINT
        name_tok = self._expect(
            TokenType.IDENT,
            "Expected a blueprint name after 'blueprint'.",
            hint="Example: blueprint Player:",
        )
        parent: Optional[str] = None
        if self._match(TokenType.FROM):
            parent = self._expect(
                TokenType.IDENT,
                "Expected parent blueprint name after 'from'.",
                hint="Example: blueprint Wizard from Character:",
            ).value

        self._expect(TokenType.COLON, f"Expected ':' after 'blueprint {name_tok.value}'.")
        self._expect(TokenType.NEWLINE, f"Expected newline after 'blueprint {name_tok.value}:'.")
        self._skip_newlines()
        self._expect(
            TokenType.INDENT,
            f"Expected indented method definitions inside 'blueprint {name_tok.value}'.",
            hint="Define methods inside a blueprint using 'define setup(...):' or 'define action():'.",
        )

        methods: list[ast.FuncDefStmt] = []
        self._skip_newlines()
        while not self._at(TokenType.DEDENT, TokenType.EOF):
            if not self._at(TokenType.DEFINE):
                raise KiddoSyntaxError(
                    f"Only 'define' methods are allowed directly inside 'blueprint {name_tok.value}'.",
                    self._cur().span(self.filename),
                    hint="Set initial properties inside 'define setup(...):' using 'me.prop = value'.",
                )
            methods.append(self._parse_func_def())
            self._skip_newlines()

        self._expect(TokenType.DEDENT, f"Expected end of 'blueprint {name_tok.value}'.")
        return ast.BlueprintDefStmt(
            span=bp_tok.span(self.filename),
            name=name_tok.value,
            parent=parent,
            methods=methods,
        )

    def _parse_try(self) -> ast.TryStmt:
        try_tok = self._advance()  # TRY
        try_body = self._parse_block("try")
        error_name: Optional[str] = None
        catch_body: Optional[list[ast.Stmt]] = None
        always_body: Optional[list[ast.Stmt]] = None

        self._skip_newlines()
        if self._match(TokenType.CATCH):
            if self._at(TokenType.IDENT):
                error_name = self._advance().value
            catch_body = self._parse_block("catch")
            self._skip_newlines()

        if self._match(TokenType.ALWAYS):
            always_body = self._parse_block("always")

        if catch_body is None and always_body is None:
            raise KiddoSyntaxError(
                "'try' block must be followed by 'catch:' or 'always:'.",
                self._cur().span(self.filename),
                hint="Add a 'catch err:' block after 'try:' to handle errors.",
            )
        return ast.TryStmt(
            span=try_tok.span(self.filename),
            try_body=try_body,
            error_name=error_name,
            catch_body=catch_body,
            always_body=always_body,
        )

    # ========================================================================
    # Expressions (Precedence Climbing / Recursive Descent)
    # ========================================================================

    def parse_expression(self) -> ast.Expr:
        return self._parse_inline_if()

    def _parse_inline_if(self) -> ast.Expr:
        expr = self._parse_or()
        if self._match(TokenType.IF):
            cond = self._parse_or()
            self._expect(
                TokenType.ELSE,
                "Expected 'else' in inline 'if' expression.",
                hint="Example: status = \"Adult\" if age >= 18 else \"Minor\"",
            )
            false_expr = self._parse_inline_if()
            return ast.InlineIf(span=expr.span, true_expr=expr, condition=cond, false_expr=false_expr)
        return expr

    def _parse_or(self) -> ast.Expr:
        left = self._parse_and()
        while self._at(TokenType.OR):
            op_tok = self._advance()
            right = self._parse_and()
            left = ast.BinaryOp(span=op_tok.span(self.filename), left=left, op="or", right=right)
        return left

    def _parse_and(self) -> ast.Expr:
        left = self._parse_equality()
        while self._at(TokenType.AND):
            op_tok = self._advance()
            right = self._parse_equality()
            left = ast.BinaryOp(span=op_tok.span(self.filename), left=left, op="and", right=right)
        return left

    def _parse_equality(self) -> ast.Expr:
        left = self._parse_comparison()
        while self._at(TokenType.EQ, TokenType.NEQ):
            op_tok = self._advance()
            right = self._parse_comparison()
            left = ast.BinaryOp(span=op_tok.span(self.filename), left=left, op=op_tok.value, right=right)
        return left

    def _parse_comparison(self) -> ast.Expr:
        left = self._parse_term()
        while True:
            tok = self._cur()
            if tok.type in (TokenType.LT, TokenType.LTE, TokenType.GT, TokenType.GTE, TokenType.IN):
                self._advance()
                right = self._parse_term()
                left = ast.BinaryOp(span=tok.span(self.filename), left=left, op=tok.value, right=right)
            elif tok.type == TokenType.NOT and self._peek().type == TokenType.IN:
                self._advance()
                self._advance()
                right = self._parse_term()
                left = ast.BinaryOp(span=tok.span(self.filename), left=left, op="not in", right=right)
            elif tok.type == TokenType.IS:
                self._advance()
                if self._match(TokenType.NOT):
                    right = self._parse_term()
                    left = ast.BinaryOp(span=tok.span(self.filename), left=left, op="is not", right=right)
                else:
                    right = self._parse_term()
                    left = ast.BinaryOp(span=tok.span(self.filename), left=left, op="is", right=right)
            else:
                break
        return left

    def _parse_term(self) -> ast.Expr:
        left = self._parse_factor()
        while self._at(TokenType.PLUS, TokenType.MINUS):
            op_tok = self._advance()
            right = self._parse_factor()
            left = ast.BinaryOp(span=op_tok.span(self.filename), left=left, op=op_tok.value, right=right)
        return left

    def _parse_factor(self) -> ast.Expr:
        left = self._parse_unary()
        while self._at(TokenType.STAR, TokenType.SLASH, TokenType.DSLASH, TokenType.PERCENT):
            op_tok = self._advance()
            right = self._parse_unary()
            left = ast.BinaryOp(span=op_tok.span(self.filename), left=left, op=op_tok.value, right=right)
        return left

    def _parse_unary(self) -> ast.Expr:
        if self._at(TokenType.MINUS, TokenType.NOT):
            op_tok = self._advance()
            operand = self._parse_unary()
            return ast.UnaryOp(span=op_tok.span(self.filename), op=op_tok.value, operand=operand)
        return self._parse_power()

    def _parse_power(self) -> ast.Expr:
        base = self._parse_postfix()
        if self._at(TokenType.CARET):
            op_tok = self._advance()
            exponent = self._parse_unary()  # Right-associative: 2 ^ 3 ^ 2 == 2 ^ (3 ^ 2)
            return ast.BinaryOp(span=op_tok.span(self.filename), left=base, op="^", right=exponent)
        return base

    def _parse_postfix(self) -> ast.Expr:
        expr = self._parse_primary()
        while True:
            if self._at(TokenType.LPAREN):
                lp = self._advance()
                args = self._parse_call_args()
                self._expect(TokenType.RPAREN, "Expected ')' after function call arguments.")
                expr = ast.CallExpr(span=lp.span(self.filename), callee=expr, args=args)
            elif self._at(TokenType.LBRACKET):
                lb = self._advance()
                start_or_idx = self.parse_expression()
                if self._match(TokenType.TO):
                    end_expr = self.parse_expression()
                    self._expect(TokenType.RBRACKET, "Expected ']' after slice range.")
                    expr = ast.SliceExpr(span=lb.span(self.filename), target=expr, start=start_or_idx, end=end_expr)
                else:
                    self._expect(TokenType.RBRACKET, "Expected ']' after index expression.")
                    expr = ast.IndexExpr(span=lb.span(self.filename), target=expr, index=start_or_idx)
            elif self._at(TokenType.DOT):
                dot = self._advance()
                nxt = self._cur()
                if nxt.type == TokenType.IDENT or nxt.type in KEYWORDS.values():
                    member_tok = self._advance()
                    expr = ast.MemberExpr(span=dot.span(self.filename), target=expr, member=str(member_tok.value))
                else:
                    raise KiddoSyntaxError(
                        "Expected a property or method name after '.'.",
                        nxt.span(self.filename),
                        hint="Example: player.name or math.sqrt(16)",
                    )
            else:
                break
        return expr

    def _parse_call_args(self) -> list[ast.CallArg]:
        args: list[ast.CallArg] = []
        seen_named = False
        if self._at(TokenType.RPAREN):
            return args
        while True:
            if self._at(TokenType.IDENT) and self._peek().type == TokenType.ASSIGN:
                name_tok = self._advance()
                self._advance()  # '='
                val = self.parse_expression()
                seen_named = True
                args.append(ast.CallArg(name=name_tok.value, value=val, span=name_tok.span(self.filename)))
            else:
                if seen_named:
                    raise KiddoSyntaxError(
                        "Positional argument cannot follow a named argument.",
                        self._cur().span(self.filename),
                        hint="Pass positional arguments first, then named arguments (e.g., fn(10, mode = \"fast\")).",
                    )
                val = self.parse_expression()
                args.append(ast.CallArg(name=None, value=val, span=val.span))
            if not self._match(TokenType.COMMA):
                break
            if self._at(TokenType.RPAREN):
                break
        return args

    def _parse_primary(self) -> ast.Expr:
        tok = self._cur()
        span = tok.span(self.filename)

        if tok.type == TokenType.NUMBER:
            self._advance()
            return ast.Literal(span=span, value=tok.value)

        if tok.type == TokenType.STRING:
            self._advance()
            return ast.Literal(span=span, value=tok.value)

        if tok.type == TokenType.FSTRING:
            self._advance()
            return self._build_interpolated_string(tok.value, span)

        if tok.type == TokenType.TRUE:
            self._advance()
            return ast.Literal(span=span, value=True)

        if tok.type == TokenType.FALSE:
            self._advance()
            return ast.Literal(span=span, value=False)

        if tok.type == TokenType.NOTHING:
            self._advance()
            return ast.Literal(span=span, value=None)

        if tok.type == TokenType.CURRENT:
            self._advance()
            return ast.CurrentExpr(span=span)

        if tok.type == TokenType.ME:
            self._advance()
            return ast.MeExpr(span=span)

        if tok.type == TokenType.DEFINE:
            # Inline anonymous function: `define(x, y = 1): x + y`
            self._advance()
            self._expect(
                TokenType.LPAREN,
                "Expected '(' for inline anonymous function.",
                hint="Inline functions look like: define(x): x * 2",
            )
            params = self._parse_param_list()
            self._expect(TokenType.RPAREN, "Expected ')' after inline function parameters.")
            self._expect(TokenType.COLON, "Expected ':' before inline function body.")
            body_expr = self.parse_expression()
            return ast.LambdaExpr(span=span, params=params, body=body_expr)

        if tok.type == TokenType.IDENT:
            self._advance()
            return ast.Identifier(span=span, name=tok.value)

        if tok.type == TokenType.LPAREN:
            self._advance()
            inner = self.parse_expression()
            self._expect(TokenType.RPAREN, "Expected closing ')'.")
            return inner

        if tok.type == TokenType.LBRACKET:
            self._advance()
            elements: list[ast.Expr] = []
            if not self._at(TokenType.RBRACKET):
                while True:
                    elements.append(self.parse_expression())
                    if not self._match(TokenType.COMMA):
                        break
                    if self._at(TokenType.RBRACKET):
                        break
            self._expect(TokenType.RBRACKET, "Expected closing ']' for List.")
            return ast.ListLiteral(span=span, elements=elements)

        if tok.type == TokenType.LBRACE:
            self._advance()
            entries: list[tuple[ast.Expr, ast.Expr]] = []
            if not self._at(TokenType.RBRACE):
                while True:
                    # Support both `{"name": "Alex"}` and `{name: "Alex"}`
                    if self._at(TokenType.IDENT) and self._peek().type == TokenType.COLON:
                        k_tok = self._advance()
                        key_expr: ast.Expr = ast.Literal(span=k_tok.span(self.filename), value=k_tok.value)
                    else:
                        key_expr = self.parse_expression()
                    self._expect(
                        TokenType.COLON,
                        "Expected ':' between Map key and value.",
                        hint="Map entries look like: {\"name\": \"Alex\", \"age\": 20}",
                    )
                    val_expr = self.parse_expression()
                    entries.append((key_expr, val_expr))
                    if not self._match(TokenType.COMMA):
                        break
                    if self._at(TokenType.RBRACE):
                        break
            self._expect(TokenType.RBRACE, "Expected closing '}' for Map.")
            return ast.MapLiteral(span=span, entries=entries)

        hint = BEGINNER_ALIAS_HINTS.get(str(tok.value)) if tok.value else None
        raise KiddoSyntaxError(
            f"Unexpected token '{tok.value if tok.value is not None else tok.type.name}' where an expression was expected.",
            span,
            hint=hint or "Check for missing values, extra operators, or unclosed parentheses.",
        )

    def _build_interpolated_string(
        self,
        raw_parts: list[tuple[bool, str, int, int]],
        span: SourceSpan,
    ) -> ast.InterpolatedString:
        ast_parts: list[ast.Expr] = []
        for is_expr, text, line, col in raw_parts:
            part_span = SourceSpan(self.filename, line, col, max(1, len(text)))
            if not is_expr:
                ast_parts.append(ast.Literal(span=part_span, value=text))
            else:
                sub_tokens = Lexer(text, self.filename).tokenize()
                # Filter structural INDENT/DEDENT/NEWLINE inside `{...}` and shift line/col to real source coords
                adjusted: list[Token] = []
                for st in sub_tokens:
                    if st.type in (TokenType.NEWLINE, TokenType.INDENT, TokenType.DEDENT):
                        continue
                    real_line = line + (st.line - 1)
                    real_col = (col + st.col - 1) if st.line == 1 else st.col
                    adjusted.append(Token(st.type, st.value, real_line, real_col, st.length))
                sub_parser = Parser(adjusted, self.filename)
                expr_node = sub_parser.parse_expression()
                if not sub_parser._at(TokenType.EOF):
                    extra = sub_parser._cur()
                    raise KiddoSyntaxError(
                        f"Unexpected '{extra.value}' inside '{{...}}' string interpolation.",
                        extra.span(self.filename),
                        hint="Each '{...}' inside a string must hold a single valid expression.",
                    )
                ast_parts.append(expr_node)
        return ast.InterpolatedString(span=span, parts=ast_parts)
