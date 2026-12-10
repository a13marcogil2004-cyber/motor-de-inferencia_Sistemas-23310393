"""LogicFlow · Sistema experto con tableaux, encadenamientos y voz.
Python 3.9+ | GUI Tkinter | Voz opcional: SpeechRecognition, PyAudio, pyttsx3.

Limitación intencional: encadenamiento sobre reglas de Horn con literales,
no sobre cualquier fórmula proposicional. Tableaux acepta las cinco conectivas.
"""
from __future__ import annotations
import json
import queue
import re
import threading
import unicodedata
from dataclasses import dataclass
from pathlib import Path
import tkinter as tk
from tkinter import ttk, messagebox

BG = '#0b1714'
PANEL = '#14251f'
CARD = '#1b3028'
TEXT = '#eaf7ee'
MUTED = '#a6bcad'
GREEN = '#59d69b'
RED = '#ff898e'
BORDER = '#365448'


def normalize(s: str) -> str:
    s = unicodedata.normalize('NFD', s.casefold())
    s = ''.join(ch for ch in s if unicodedata.category(ch) != 'Mn')
    return re.sub(r'\s+', ' ', s.strip(' \t\r\n.,;:!?¿¡'))


def pretty(ast) -> str:
    typ = ast[0]
    if typ == 'atom':
        return ast[1]
    if typ == 'not':
        v = pretty(ast[1])
        return f'¬{v}' if ast[1][0] == 'atom' else f'¬({v})'
    a, b = pretty(ast[1]), pretty(ast[2])
    return f'({a} {dict(and_="∧", or_="∨", imp="→", iff="↔")[typ]} {b})'


def neg(ast):
    return ast[1] if ast[0] == 'not' else ('not', ast)


class KnowledgeBase:
    def __init__(self):
        self.rules: list[str] = []
        self.atoms: dict[str, tuple[str, str]] = {}
        self.formulas: list[tuple] = []
        self.errors: list[str] = []

    def atom(self, text):
        text = text.strip(' \t\r\n.,;:!?¿¡')
        key = normalize(text)
        if not key:
            raise ValueError('Hay una proposición vacía.')
        if key not in self.atoms:
            idx = len(self.atoms)
            letter = chr(ord('p') + idx) if idx < 11 else f'p{idx + 1}'
            self.atoms[key] = (letter, text)
        return ('atom', self.atoms[key][0])

    def parse(self, text):
        text = text.strip(' \t\r\n.,;:!?¿¡')
        if not text:
            raise ValueError('Escribe una regla o un hecho.')
        # Las equivalencias se comprueban antes que las implicaciones.
        match = re.match(r'^(.+?)\s+si\s+y\s+solo\s+si\s+(.+)$', text, re.I)
        if match:
            return ('iff', self.parse(match[1]), self.parse(match[2]))
        match = re.match(r'^si\s+(.+?)\s*(?:,\s*entonces\s+|\s+entonces\s+|,\s*)(.+)$', text, re.I)
        if match:
            return ('imp', self.parse(match[1]), self.parse(match[2]))
        # Agrupación explícita mediante paréntesis: se divide solo al nivel externo.
        if text.startswith('(') and text.endswith(')'):
            depth = 0
            outer = True
            for pos, ch in enumerate(text):
                depth += (ch == '(') - (ch == ')')
                if depth == 0 and pos < len(text) - 1:
                    outer = False
            if depth == 0 and outer:
                return self.parse(text[1:-1])
        if text.count('(') != text.count(')'):
            raise ValueError('Paréntesis sin pareja.')
        for words, typ in (((' o ',), 'or_'), ((' y ', ' pero '), 'and_')):
            level = 0
            lower = text.casefold()
            for i, ch in enumerate(text):
                level += (ch == '(') - (ch == ')')
                if level != 0:
                    continue
                for sep in words:
                    if lower.startswith(sep, i):
                        left, right = text[:i], text[i+len(sep):]
                        if not left.strip() or not right.strip():
                            raise ValueError('Conectivo sin proposición completa.')
                        return (typ, self.parse(left), self.parse(right))
        if re.match(r'^no\s+', text, re.I):
            return ('not', self.parse(re.sub(r'^no\s+', '', text, count=1, flags=re.I)))
        if normalize(text) in ('y', 'o', 'no', 'entonces'):
            raise ValueError('Conectivo sin proposición.')
        return self.atom(text)

    def add(self, rule):
        # Crear en instancia temporal para evitar dejar átomos huérfanos al fallar.
        saved = dict(self.atoms)
        try:
            formula = self.parse(rule)
        except Exception:
            self.atoms = saved
            raise
        self.rules.append(rule.strip())
        self.formulas.append(formula)

    def load(self, rules):
        self.rules, self.atoms, self.formulas, self.errors = [], {}, [], []
        for idx, rule in enumerate(rules, 1):
            try:
                self.add(str(rule))
            except ValueError as exc:
                self.errors.append(f'R{idx}: {exc}')

    def symbol_text(self, symbol):
        for _, (letter, meaning) in self.atoms.items():
            if letter == symbol:
                return meaning
        return symbol

    def literal(self, node):
        if node[0] == 'atom':
            return node[1]
        if node[0] == 'not' and node[1][0] == 'atom':
            return '¬' + node[1][1]
        return None

    def literal_text(self, literal):
        is_neg = literal.startswith('¬')
        name = literal[1:] if is_neg else literal
        return ('no ' if is_neg else '') + self.symbol_text(name)

    def horn(self):
        """Extrae reglas de Horn. Los hechos son literales, y los antecedentes
        son conjunciones de literales. Se omiten otras fórmulas con aviso.
        """
        facts = []
        implications = []
        skipped = []
        def requirements(node):
            if node[0] == 'and_':
                a = requirements(node[1]); b = requirements(node[2])
                return a + b if a is not None and b is not None else None
            lit = self.literal(node)
            return [lit] if lit is not None else None
        for i, node in enumerate(self.formulas, 1):
            lit = self.literal(node)
            if lit is not None:
                facts.append((i, lit))
            elif node[0] == 'imp':
                pre = requirements(node[1]); post = self.literal(node[2])
                if pre is not None and post is not None:
                    implications.append((i, pre, post))
                else:
                    skipped.append(f'R{i}: no es una regla Horn (conclusión simple y condiciones con «y»).')
            else:
                skipped.append(f'R{i}: no es un hecho simple ni una implicación Horn.')
        return facts, implications, skipped

    def forward(self):
        facts, implications, skipped = self.horn()
        known = set()
        steps = []
        for i, literal in facts:
            if literal not in known:
                known.add(literal)
                steps.append(f'Hecho R{i}: {literal} = V ({self.literal_text(literal)}).')
        changed = True
        while changed:
            changed = False
            for i, pre, post in implications:
                if all(x in known for x in pre) and post not in known:
                    known.add(post)
                    conditions = ' y '.join(f'{p} = V' for p in pre)
                    steps.append(f'R{i} se dispara porque {conditions} → {post} = V ({self.literal_text(post)}).')
                    changed = True
        contradictions = [x for x in known if '¬' not in x and '¬' + x in known]
        return known, steps, skipped, contradictions

    def backward(self, goal):
        target_ast = self.parse(goal)
        target = self.literal(target_ast)
        if target is None:
            raise ValueError('La meta debe ser una proposición simple o su negación.')
        facts, implications, skipped = self.horn()
        known_facts = {lit: i for i, lit in facts}
        lines = [f'META: demostrar {target} ({self.literal_text(target)})']
        def prove(lit, depth, active):
            pad = '  ' * depth
            if lit in known_facts:
                lines.append(f'{pad}✓ {lit}: hecho R{known_facts[lit]}.')
                return True
            if lit in active:
                lines.append(f'{pad}↺ {lit}: dependencia circular; se descarta esta vía.')
                return False
            candidates = [(i, pre) for i, pre, post in implications if post == lit]
            if not candidates:
                lines.append(f'{pad}✗ {lit}: no hay un hecho ni una regla que lo demuestre.')
                return False
            for i, pre in candidates:
                lines.append(f'{pad}↳ Intentar R{i} para {lit}; submetas: {", ".join(pre)}.')
                if all(prove(p, depth+1, active | {lit}) for p in pre):
                    lines.append(f'{pad}✓ R{i} demuestra {lit}.')
                    return True
                lines.append(f'{pad}✗ R{i} no pudo completar todas sus submetas.')
            return False
        proved = prove(target, 0, set())
        lines.append('RESULTADO: META DEMOSTRADA.' if proved else 'RESULTADO: NO SE PUDO DEMOSTRAR con las reglas Horn disponibles.')
        return proved, '\n'.join(lines), skipped


@dataclass
class Branch:
    items: list
    processed: set
    tag: str = ''


def semantic_tableaux(formulas, max_branches=512, max_steps=3000):
    """Tableaux satisfacibilidad (fórmulas iniciales todas verdaderas)."""
    pending = [Branch(list(formulas), set())]
    finished = []
    total_steps = 0
    while pending:
        branch = pending.pop()
        while True:
            total_steps += 1
            if total_steps > max_steps or len(pending) + len(finished) > max_branches:
                raise RuntimeError('Análisis demasiado grande; se alcanzó el límite de seguridad.')
            literals = set()
            contradiction = None
            for f in branch.items:
                if f[0] == 'atom':
                    val = f[1]
                elif f[0] == 'not' and f[1][0] == 'atom':
                    val = '¬' + f[1][1]
                else:
                    continue
                if ('¬' + val if not val.startswith('¬') else val[1:]) in literals:
                    contradiction = val
                literals.add(val)
            if contradiction:
                finished.append((branch, False, literals))
                break
            idx = next((i for i, f in enumerate(branch.items) if i not in branch.processed and
                        not (f[0] == 'atom' or (f[0] == 'not' and f[1][0] == 'atom'))), None)
            if idx is None:
                finished.append((branch, True, literals))
                break
            branch.processed.add(idx)
            f = branch.items[idx]
            t = f[0]
            alpha = None
            beta = None
            if t == 'and_': alpha = [f[1], f[2]]
            elif t == 'or_': beta = [[f[1]], [f[2]]]
            elif t == 'imp': beta = [[neg(f[1])], [f[2]]]
            elif t == 'iff': beta = [[f[1], f[2]], [neg(f[1]), neg(f[2])]]
            elif t == 'not':
                x = f[1]; k = x[0]
                if k == 'not': alpha = [x[1]]
                elif k == 'and_': beta = [[neg(x[1])], [neg(x[2])]]
                elif k == 'or_': alpha = [neg(x[1]), neg(x[2])]
                elif k == 'imp': alpha = [x[1], neg(x[2])]
                elif k == 'iff': beta = [[x[1], neg(x[2])], [neg(x[1]), x[2]]]
            if alpha is not None:
                for item in alpha:
                    if item not in branch.items: branch.items.append(item)
            elif beta is not None:
                b1 = Branch(branch.items.copy(), branch.processed.copy(), branch.tag + 'I')
                b2 = Branch(branch.items.copy(), branch.processed.copy(), branch.tag + 'D')
                for item in beta[0]:
                    if item not in b1.items: b1.items.append(item)
                for item in beta[1]:
                    if item not in b2.items: b2.items.append(item)
                pending.extend([b2, b1])
                break
    return finished


def downloads_path():
    home = Path.home()
    # Windows puede redirigir Descargas; busca ubicaciones comunes.
    candidates = [home / 'Downloads', home / 'Descargas', home / 'OneDrive' / 'Downloads', home / 'OneDrive' / 'Descargas']
    for p in candidates:
        if p.is_dir(): return p
    # Windows Known Folder API reconoce Descargas incluso si fue redirigida.
    try:
        import ctypes
        from ctypes import wintypes
        from uuid import UUID
        class GUID(ctypes.Structure):
            _fields_ = [('Data1', wintypes.DWORD), ('Data2', wintypes.WORD), ('Data3', wintypes.WORD), ('Data4', ctypes.c_ubyte * 8)]
        uid = UUID('374DE290-123F-4565-9164-39C4925E467B')
        g = GUID(uid.time_low, uid.time_mid, uid.time_hi_version, (ctypes.c_ubyte * 8)(*uid.bytes[8:]))
        out = ctypes.c_wchar_p()
        if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0:
            p = Path(out.value)
            ctypes.windll.ole32.CoTaskMemFree(out)
            return p
    except Exception:
        pass
    path = home / 'Downloads'
    path.mkdir(parents=True, exist_ok=True)
    return path


class LogicFlowApp(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('LogicFlow | Motor de inferencia')
        self.geometry('1180x760')
        self.minsize(780, 570)
        self.configure(bg=BG)
        self.kb = KnowledgeBase()
        self.saved_file = downloads_path() / 'LogicFlow_base_conocimiento.json'
        self.voice_queue = queue.Queue()
        self.voice_busy = False
        self._styles()
        self._layout()
        self._load()
        self.after(150, self._voice_poll)

    def _styles(self):
        style = ttk.Style(self)
        style.theme_use('clam')
        style.configure('TNotebook', background=BG, borderwidth=0)
        style.configure('TNotebook.Tab', background=PANEL, foreground=MUTED, padding=(18, 12), borderwidth=0, font=('Segoe UI', 10, 'bold'))
        style.map('TNotebook.Tab', background=[('selected', CARD)], foreground=[('selected', GREEN)])
        style.configure('Logic.Treeview', background=PANEL, foreground=TEXT, fieldbackground=PANEL,
                        rowheight=29, borderwidth=0, font=('Segoe UI', 10))
        style.configure('Logic.Treeview.Heading', background=CARD, foreground=GREEN, font=('Segoe UI', 10, 'bold'))
        style.map('Logic.Treeview', background=[('selected', '#315b46')])

    def _label(self, parent, content, size=10, color=TEXT, bold=False, **opts):
        return tk.Label(parent, text=content, bg=parent.cget('bg'), fg=color,
                        font=('Segoe UI', size, 'bold' if bold else 'normal'), **opts)

    def _button(self, parent, text, command, primary=False):
        btn = tk.Button(parent, text=text, command=command, cursor='hand2', relief='flat', bd=0,
                        bg=GREEN if primary else CARD, fg=BG if primary else TEXT,
                        activebackground='#9aefc4' if primary else '#2c5341', activeforeground=BG if primary else TEXT,
                        font=('Segoe UI', 10, 'bold'), padx=15, pady=10)
        return btn

    def _text(self, parent, height=5):
        return tk.Text(parent, height=height, wrap='word', undo=True, relief='flat',
                       font=('Consolas', 11), bg=PANEL, fg=TEXT, insertbackground=GREEN,
                       selectbackground='#36644d', padx=12, pady=10)

    def _layout(self):
        head = tk.Frame(self, bg=BG)
        head.pack(fill='x', padx=22, pady=(18, 7))
        self._label(head, '◈  LOGICFLOW', 22, GREEN, True).pack(side='left')
        self._label(head, 'SISTEMAS EXPERTOS  ·  TABLEAUX + ENCADENAMIENTOS + VOZ', 9, MUTED).pack(side='right')
        self.status = tk.StringVar(value='Listo')
        ttk.Separator(self, orient='horizontal').pack(fill='x', padx=22, pady=(3, 8))
        tabs = ttk.Notebook(self)
        tabs.pack(fill='both', expand=True, padx=20, pady=(5, 6))
        self.tabs = tabs
        self.tab_base = tk.Frame(tabs, bg=BG)
        self.tab_tableaux = tk.Frame(tabs, bg=BG)
        self.tab_forward = tk.Frame(tabs, bg=BG)
        self.tab_backward = tk.Frame(tabs, bg=BG)
        for tab, name in ((self.tab_base, '01  Base de conocimiento'), (self.tab_tableaux, '02  Árbol semántico'),
                          (self.tab_forward, '03  Hacia adelante'), (self.tab_backward, '04  Hacia atrás + voz')):
            tabs.add(tab, text=name)
        self._base_tab()
        self._tableaux_tab()
        self._forward_tab()
        self._backward_tab()
        footer = tk.Frame(self, bg=BG)
        footer.pack(fill='x', padx=22, pady=(4, 12))
        tk.Label(footer, textvariable=self.status, bg=BG, fg=MUTED, font=('Segoe UI', 9),
                 anchor='w').pack(side='left', fill='x', expand=True)
        self._label(footer, '23310395  ·  Guardado en Descargas', 9, MUTED).pack(side='right')

    def _base_tab(self):
        container = self.tab_base
        self._label(container, 'Reglas y hechos en español', 16, TEXT, True).pack(anchor='w', pady=(10, 4))
        self._label(container, 'Una regla por línea. Ej.: Si es de día, entonces voy a trabajar', 10, MUTED).pack(anchor='w')
        self.entry = self._text(container, 5)
        self.entry.pack(fill='x', pady=(12, 8))
        bar = tk.Frame(container, bg=BG)
        bar.pack(fill='x', pady=(0, 12))
        self._button(bar, '＋ Agregar reglas', self.add_rules, True).pack(side='left', padx=(0, 8))
        self._button(bar, '🎙 Dictar regla', lambda: self.listen('rules')).pack(side='left', padx=(0, 8))
        self._button(bar, 'Guardar ahora', self.save).pack(side='left', padx=(0, 8))
        self._button(bar, 'Borrar todo', self.clear).pack(side='left')
        paned = tk.PanedWindow(container, orient='horizontal', sashwidth=8, bg=BG, relief='flat', bd=0)
        paned.pack(fill='both', expand=True)
        left = tk.Frame(paned, bg=BG)
        right = tk.Frame(paned, bg=BG)
        paned.add(left, minsize=220, stretch='always')
        paned.add(right, minsize=270, stretch='always')
        self._label(left, 'ÁTOMOS', 11, GREEN, True).pack(anchor='w', pady=(0, 6))
        atoms_frame = tk.Frame(left, bg=PANEL)
        atoms_frame.pack(fill='both', expand=True, padx=(0, 7))
        self.atom_table = ttk.Treeview(atoms_frame, columns=('letra', 'significado'), show='headings', style='Logic.Treeview')
        self.atom_table.heading('letra', text='Símbolo'); self.atom_table.heading('significado', text='Significado')
        self.atom_table.column('letra', width=75, stretch=False); self.atom_table.column('significado', width=240)
        self.atom_table.pack(fill='both', expand=True)
        self._label(right, 'REGLAS Y FÓRMULAS', 11, GREEN, True).pack(anchor='w', pady=(0, 6))
        self.rule_table = ttk.Treeview(right, columns=('id', 'formula', 'texto'), show='headings', style='Logic.Treeview')
        for c, title, width in (('id', 'ID', 48), ('formula', 'Fórmula', 185), ('texto', 'Texto original', 340)):
            self.rule_table.heading(c, text=title)
            self.rule_table.column(c, width=width, stretch=(c != 'id'))
        self.rule_table.pack(fill='both', expand=True)

    def _tableaux_tab(self):
        t = self.tab_tableaux
        top = tk.Frame(t, bg=BG); top.pack(fill='x', pady=(12, 8))
        self._button(top, '▶ Analizar árbol', self.analyze_tableaux, True).pack(side='left')
        self._label(top, 'Todas las reglas se consideran verdaderas. Las ramas abiertas son modelos posibles.', 10, MUTED).pack(side='left', padx=14)
        graph_frame = tk.Frame(t, bg=PANEL, height=245)
        graph_frame.pack(fill='x', pady=(4, 9))
        graph_frame.pack_propagate(False)
        self.graph = tk.Canvas(graph_frame, bg=PANEL, highlightthickness=0, height=225)
        graph_scroll = ttk.Scrollbar(graph_frame, orient='horizontal', command=self.graph.xview)
        self.graph.configure(xscrollcommand=graph_scroll.set)
        self.graph.pack(fill='both', expand=True)
        graph_scroll.pack(fill='x')
        self.tableaux_text = self._text(t, 15)
        self.tableaux_text.pack(fill='both', expand=True)
        self.tableaux_text.insert('end', 'Agrega reglas y selecciona «Analizar árbol».')
        self.tableaux_text.config(state='disabled')

    def _forward_tab(self):
        t = self.tab_forward
        top = tk.Frame(t, bg=BG); top.pack(fill='x', pady=(12, 8))
        self._button(top, '▶ Ejecutar encadenamiento', self.run_forward, True).pack(side='left')
        self._button(top, '🔊 Leer resultado', lambda: self.speak(self.forward_text.get('1.0', 'end'))).pack(side='left', padx=9)
        self._label(t, 'Deducción por reglas de Horn: hechos + condiciones unidas por «y» → conclusión simple.', 10, MUTED).pack(anchor='w', pady=(3, 10))
        self.forward_text = self._text(t, 26)
        self.forward_text.pack(fill='both', expand=True)

    def _backward_tab(self):
        t = self.tab_backward
        self._label(t, '¿Qué quieres demostrar?', 16, TEXT, True).pack(anchor='w', pady=(12, 6))
        self.goal = tk.Entry(t, font=('Segoe UI', 12), bg=PANEL, fg=TEXT, relief='flat', insertbackground=GREEN)
        self.goal.pack(fill='x', ipady=12, pady=(0, 10))
        self.goal.insert(0, 'voy a trabajar')
        row = tk.Frame(t, bg=BG); row.pack(fill='x', pady=(0, 8))
        self._button(row, '▶ Demostrar meta', self.run_backward, True).pack(side='left', padx=(0, 8))
        self._button(row, '🎙 Dictar pregunta', lambda: self.listen('goal')).pack(side='left', padx=(0, 8))
        self._button(row, '🔊 Leer respuesta', lambda: self.speak(self.backward_text.get('1.0', 'end'))).pack(side='left')
        self._label(t, 'Ejemplo de pregunta: «¿voy a trabajar?» o «no voy a trabajar».', 10, MUTED).pack(anchor='w', pady=(0, 9))
        self.backward_text = self._text(t, 25)
        self.backward_text.pack(fill='both', expand=True)

    def _put(self, widget, text):
        widget.config(state='normal')
        widget.delete('1.0', 'end')
        widget.insert('1.0', text)
        widget.config(state='disabled')

    def _status(self, text): self.status.set(text)

    def refresh(self):
        for table in (self.atom_table, self.rule_table):
            for item in table.get_children(): table.delete(item)
        for letter, meaning in self.kb.atoms.values():
            self.atom_table.insert('', 'end', values=(letter, meaning))
        for i, (raw, form) in enumerate(zip(self.kb.rules, self.kb.formulas), 1):
            self.rule_table.insert('', 'end', values=(f'R{i}', pretty(form), raw))

    def add_rules(self):
        lines = [s.strip() for s in self.entry.get('1.0', 'end').splitlines() if s.strip()]
        errors = []
        success = 0
        for line in lines:
            try:
                self.kb.add(line)
                success += 1
            except ValueError as exc:
                errors.append(f'«{line}»: {exc}')
        if success:
            self.entry.delete('1.0', 'end')
            self.refresh(); self.save(quiet=True)
            self._status(f'Se agregaron {success} reglas. Guardado automático en Descargas.')
        if errors:
            messagebox.showwarning('No se pudieron analizar todas las reglas', '\n'.join(errors))

    def save(self, quiet=False):
        try:
            data = {'version': 2, 'reglas': self.kb.rules,
                    'atomos': [{'letra': l, 'significado': s} for l, s in self.kb.atoms.values()]}
            self.saved_file.parent.mkdir(parents=True, exist_ok=True)
            self.saved_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
            if not quiet: self._status('Guardado: ' + str(self.saved_file))
        except OSError as exc:
            messagebox.showerror('Error al guardar', str(exc))

    def _load(self):
        if not self.saved_file.exists(): return
        try:
            data = json.loads(self.saved_file.read_text(encoding='utf-8'))
            rules = data.get('reglas', data.get('rules', []))
            # Se reconstruyen los átomos para conservar la correspondencia con las reglas.
            if not isinstance(rules, list): raise ValueError('Formato de reglas no válido')
            self.kb.load(rules)
            self.refresh()
            self._status(f'Se recuperaron {len(self.kb.rules)} reglas desde Descargas.')
            if self.kb.errors: messagebox.showwarning('Reglas no recuperadas', '\n'.join(self.kb.errors))
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            messagebox.showwarning('Error al cargar datos', str(exc))

    def clear(self):
        if not messagebox.askyesno('Borrar base de conocimiento', '¿Eliminar todas las reglas y actualizar el JSON de Descargas?'):
            return
        self.kb.load([])
        self.refresh()
        self.save(quiet=True)
        self._status('Base de conocimiento borrada.')
        for w in (self.tableaux_text, self.forward_text, self.backward_text): self._put(w, '')

    def analyze_tableaux(self):
        if not self.kb.formulas:
            messagebox.showinfo('Sin reglas', 'Primero agrega reglas o hechos.'); return
        try:
            branches = semantic_tableaux(self.kb.formulas)
        except RuntimeError as exc:
            messagebox.showerror('Límite de análisis', str(exc)); return
        opened = [x for x in branches if x[1]]
        closed = [x for x in branches if not x[1]]
        lines = [f'TABLEAUX SEMÁNTICOS  ·  {len(branches)} ramas: {len(opened)} abiertas / {len(closed)} cerradas',
                 'Se supone que todas las reglas iniciales son verdaderas.', '']
        for i, (branch, is_open, lits) in enumerate(branches, 1):
            lines.append(f'RAMA {i} {"✓ ABIERTA" if is_open else "✕ CERRADA"}  ·  ruta {branch.tag or "raíz"}')
            for j, f in enumerate(branch.items):
                lines.append(f'  {"✓" if j in branch.processed else "·"} {pretty(f)}')
            if is_open:
                lines.append('  Asignación: ' + (', '.join(f'{name} = {"F" if "¬"+name in lits else "V" if name in lits else "libre"}'
                                             for name, _ in self.kb.atoms.values()) or '(sin átomos)'))
            else:
                lines.append('  ✕ Contradicción: algún átomo y su negación.')
            lines.append('')
        lines.append('BASE SATISFACIBLE: existe al menos una rama abierta.' if opened else
                     'BASE INSATISFACIBLE: todas las ramas están cerradas.')
        self._put(self.tableaux_text, '\n'.join(lines))
        self._draw_tree(branches)
        self._status('Árbol analizado: ' + str(len(opened)) + ' ramas abiertas.')

    def _draw_tree(self, branches):
        """Dibuja la bifurcación de ramas en un lienzo desplazable."""
        canvas = self.graph
        canvas.delete('all')
        paths = [(b.tag or '', is_open) for b, is_open, _ in branches]
        leaves = sorted(paths, key=lambda item: item[0])
        max_depth = max((len(path) for path, _ in leaves), default=0)
        leaf_gap = 155
        width = max(700, 120 + leaf_gap * len(leaves))
        height = max(210, 115 + 90 * max_depth)
        coords = {}
        for ix, (path, open_) in enumerate(leaves):
            coords[path] = (75 + ix * leaf_gap, 70 + 88 * len(path))
        prefixes = {''}
        for path, _ in leaves:
            prefixes.update(path[:i] for i in range(1, len(path)+1))
        for depth in range(max_depth-1, -1, -1):
            for pref in prefixes:
                if len(pref) == depth:
                    children = [coords[k][0] for k in (pref+'I', pref+'D') if k in coords]
                    if children:
                        coords[pref] = (sum(children)/len(children), 70 + 88 * depth)
        for pref in sorted(prefixes, key=lambda x: len(x)):
            if not pref: continue
            x, y = coords[pref]
            parent_x, parent_y = coords[pref[:-1]]
            canvas.create_line(parent_x, parent_y + 16, x, y - 16, fill='#6cae89', width=2)
        leaf_status = {path: flag for path, flag in leaves}
        for pref in sorted(prefixes, key=lambda x: len(x)):
            x, y = coords[pref]
            if pref in leaf_status:
                opened = leaf_status[pref]
                fill = '#1a553c' if opened else '#572e34'
                edge = GREEN if opened else RED
                label = ('✓ ABIERTA' if opened else '✕ CERRADA') + (f'\n{pref}' if pref else '')
                half_w = 61
            else:
                fill = '#2d4639'; edge = '#6cae89'
                label = 'REGLAS' if not pref else 'Rama ' + pref
                half_w = 52
            canvas.create_rectangle(x-half_w, y-20, x+half_w, y+20,
                                    fill=fill, outline=edge, width=2)
            canvas.create_text(x, y, text=label, fill=TEXT,
                               font=('Segoe UI', 9, 'bold'), justify='center')
        canvas.configure(scrollregion=(0, 0, width, height))

    def run_forward(self):
        known, steps, skipped, contradictions = self.kb.forward()
        lines = ['ENCADENAMIENTO HACIA ADELANTE', ''] + (steps or ['No hay hechos para comenzar.'])
        lines += ['', 'HECHOS DEDUCIDOS: ' + (', '.join(sorted(known)) if known else '(ninguno)')]
        if contradictions:
            lines += ['', '⚠ Contradicciones explícitas: ' + ', '.join(sorted(contradictions))]
        if skipped:
            lines += ['', 'FÓRMULAS NO UTILIZADAS POR ESTE MOTOR:', *skipped]
        self._put(self.forward_text, '\n'.join(lines))
        self._status(f'Encadenamiento terminado: {len(known)} hechos conocidos.')

    def run_backward(self):
        goal = self.goal.get().strip().strip('¿? ')
        if goal.casefold().startswith('demuestra '): goal = goal[9:].strip()
        if not goal:
            messagebox.showinfo('Meta vacía', 'Escribe la meta.'); return
        try:
            result, proof, skipped = self.kb.backward(goal)
        except ValueError as exc:
            messagebox.showwarning('Meta inválida', str(exc)); return
        if skipped:
            proof += '\n\nFÓRMULAS NO UTILIZADAS POR ESTE MOTOR:\n' + '\n'.join(skipped)
        self._put(self.backward_text, proof)
        self._status('Meta demostrada.' if result else 'Meta no demostrada; no equivale a demostrar su falsedad.')
        return result

    def listen(self, target):
        if self.voice_busy: return
        try:
            import speech_recognition as sr
        except ImportError:
            messagebox.showinfo('Activar reconocimiento de voz',
                'Instala las dependencias:\n\npython -m pip install SpeechRecognition PyAudio\n\n'
                'El reconocimiento con Google requiere conexión a Internet.'); return
        self.voice_busy = True
        self._status('Escuchando... habla después de abrir el micrófono.')
        def worker():
            try:
                recognizer = sr.Recognizer()
                with sr.Microphone() as source:
                    recognizer.adjust_for_ambient_noise(source, duration=0.6)
                    audio = recognizer.listen(source, timeout=7, phrase_time_limit=15)
                words = recognizer.recognize_google(audio, language='es-MX')
                self.voice_queue.put(('heard', target, words))
            except Exception as exc:
                self.voice_queue.put(('error', target, str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _voice_poll(self):
        try:
            while True:
                kind, target, text = self.voice_queue.get_nowait()
                if kind == 'heard':
                    if target == 'rules':
                        self.entry.insert('end', text + '\n')
                        self.tabs.select(self.tab_base)
                        self._status('Regla dictada; revisa el texto y pulsa «Agregar reglas».')
                    else:
                        self.goal.delete(0, 'end')
                        self.goal.insert(0, text.strip('¿? '))
                        self.tabs.select(self.tab_backward)
                        result = self.run_backward()
                        if result is not None:
                            self.speak('Sí, la meta se puede demostrar.' if result else
                                       'No se pudo demostrar la meta con los hechos y reglas disponibles.')
                        self._status('Pregunta dictada y analizada.')
                else:
                    self._status('No se pudo reconocer la voz.')
                    messagebox.showwarning('Micrófono o reconocimiento', text)
                self.voice_busy = False
        except queue.Empty:
            pass
        self.after(150, self._voice_poll)

    def speak(self, phrase):
        phrase = phrase.strip()
        if not phrase:
            messagebox.showinfo('Sin respuesta', 'Primero ejecuta un análisis.'); return
        try:
            import pyttsx3
        except ImportError:
            messagebox.showinfo('Activar respuesta por voz', 'Instala la dependencia:\n\npython -m pip install pyttsx3')
            return
        def worker():
            try:
                engine = pyttsx3.init()
                engine.setProperty('rate', 155)
                # Intentar voz española si está instalada en Windows.
                for voice in engine.getProperty('voices'):
                    meta = (voice.id + ' ' + voice.name + ' ' + str(voice.languages)).lower()
                    if 'spanish' in meta or 'es_' in meta or 'es-' in meta or 'español' in meta:
                        engine.setProperty('voice', voice.id)
                        break
                engine.say(phrase[:3500])
                engine.runAndWait()
            except Exception as exc:
                self.voice_queue.put(('error', 'tts', str(exc)))
        threading.Thread(target=worker, daemon=True).start()
        self._status('Leyendo respuesta en voz alta...')


if __name__ == '__main__':
    LogicFlowApp().mainloop()
