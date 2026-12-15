#!/usr/bin/env python3
"""Build the standalone ``co_erp_tally`` addon from the private CPABooks sources.

The private ``cpabooks_erp_tally`` glue depends on cpabooks_erp_services and
cpabooks_tally, which pull in further private / third-party addons. The Apps
store only accepts Community dependencies, so this script merges every LGPL
part of that tree into one addon:

    activity       <- all_in_one_schedule_activity_management (Cybrosys, LGPL-3)
    project_extend <- cpabooks_project_extend
    sequences      <- cpabooks_sequences
    erp_services   <- cpabooks_erp_services
    tally          <- cpabooks_tally
    erp_tally      <- cpabooks_erp_tally

OPL-1 addons (bi_subtask, sh_pdc, account_dynamic_reports) and the AGPL
dynamic_xlsx/report_xlsx are NOT bundled; the few places that used them are
patched below to work without them.

Usage:  python3 scripts/build_co_erp_tally.py [SOURCE_DIR]
SOURCE_DIR defaults to ../cpabooks-custom. The target directory is recreated.
"""
import ast
import collections
import pprint
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT.parent / 'cpabooks-custom'
TECH = 'co_erp_tally'
DST = ROOT / TECH

# Order matters: python classes and data load in this order.
PARTS = [
    ('all_in_one_schedule_activity_management', 'activity'),
    ('cpabooks_project_extend', 'project_extend'),
    ('cpabooks_sequences', 'sequences'),
    ('cpabooks_erp_services', 'erp_services'),
    ('cpabooks_tally', 'tally'),
    ('cpabooks_erp_tally', 'erp_tally'),
]
PART_OF = dict(PARTS)
DROPPED = {'bi_subtask', 'sh_pdc', 'local_banks_config', 'account_dynamic_reports',
           'dynamic_xlsx', 'report_xlsx'}
SKIP_DIRS = {'__pycache__', 'migrations', 'i18n', 'doc', 'log', '.git'}
TEXT_EXT = {'.py', '.xml', '.csv', '.js', '.scss', '.css', '.less', '.html', '.txt', '.md', '.rst', '.json'}

# Files dropped per part (relative to the part root).
DROP_FILES = {
    'sequences': ['models/pdc_voucher.py', 'models/helpdesk_ticket.py', 'views/helpdesk_ticket.xml'],
    'project_extend': ['models/planning_slot.py', 'views/planning.xml'],
}


def manifest(mod):
    return ast.literal_eval((SRC / mod / '__manifest__.py').read_text())


def sub(path, old, new, count=1):
    text = path.read_text()
    if old not in text:
        raise SystemExit('patch failed: %s: %r' % (path, old[:80]))
    path.write_text(text.replace(old, new, count if count else -1))


def copy_parts():
    if DST.exists():
        shutil.rmtree(DST)
    DST.mkdir()
    for mod, part in PARTS:
        src = SRC / mod
        for path in src.rglob('*'):
            rel = path.relative_to(src)
            if any(p in SKIP_DIRS for p in rel.parts) or path.is_dir():
                continue
            if rel.name in ('__manifest__.py', 'LICENSE', 'COPYING', 'COPYING.LESSER') or path.suffix in ('.pyc', '.po', '.pot'):
                continue
            if str(rel) in DROP_FILES.get(part, []):
                continue
            if rel.parts[0] == 'static':
                if rel.parts[1:2] == ('description',):
                    continue
                target = DST / 'static' / part / Path(*rel.parts[1:])
            else:
                target = DST / part / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
        (DST / part / '__init__.py').touch()


def collect_xml_ids():
    """Find record ids defined in more than one part; rename the later ones."""
    owners = collections.defaultdict(list)
    for mod, part in PARTS:
        ids = set()
        for f in (DST / part).rglob('*.xml'):
            ids.update(re.findall(r'<(?:record|template|menuitem|report|act_window)\b[^>]*?\bid="([A-Za-z0-9_]+)"', f.read_text()))
        for f in (DST / part).rglob('ir.model.access.csv'):
            ids.update(l.split(',')[0] for l in f.read_text().splitlines()[1:] if l.strip())
        for i in ids:
            owners[i].append(part)
    renames = {}
    for xid, parts in owners.items():
        for part in parts[1:]:
            renames[(part, xid)] = '%s_%s' % (part, xid)
    return renames


def rewrite(renames):
    mods = '|'.join(re.escape(m) for m, _ in PARTS)
    for path in DST.rglob('*'):
        if not path.is_file() or path.suffix not in TEXT_EXT:
            continue
        rel = path.relative_to(DST)
        part = rel.parts[1] if rel.parts[0] == 'static' else rel.parts[0]
        text = orig = path.read_text()
        # 1. python imports
        text = re.sub(r'odoo\.addons\.(%s)\b' % mods, lambda m: 'odoo.addons.%s.%s' % (TECH, PART_OF[m.group(1)]), text)
        text = re.sub(r'from odoo\.addons import (%s)\b' % mods, lambda m: 'from odoo.addons.%s import %s as %s' % (TECH, PART_OF[m.group(1)], m.group(1)), text)
        # 2. static urls
        text = re.sub(r'/(%s)/static/' % mods, lambda m: '/%s/static/%s/' % (TECH, PART_OF[m.group(1)]), text)
        # 3. JS module names stay unique per part
        if path.suffix == '.js':
            text = re.sub(r'''((?:odoo\.define|require)\(\s*['"])(%s)\.''' % mods,
                          lambda m: '%s%s.%s.' % (m.group(1), TECH, PART_OF[m.group(2)]), text)
        # 4. renamed (colliding) ids, qualified and own-part unqualified refs
        for (rpart, xid), new in renames.items():
            rmod = [m for m, p in PARTS if p == rpart][0]
            text = re.sub(r'\b%s\.%s\b' % (re.escape(rmod), re.escape(xid)), '%s.%s' % (TECH, new), text)
            if rpart == part:
                text = re.sub(r'''(\b(?:id|ref|inherit_id|t-call|parent|action)=["'])%s(["'])''' % re.escape(xid),
                              r'\g<1>%s\g<2>' % new, text)
                text = re.sub(r'%%\(%s\)' % re.escape(xid), '%%(%s)' % new, text)
                if path.name == 'ir.model.access.csv':
                    text = re.sub(r'^%s,' % re.escape(xid), new + ',', text, flags=re.M)
        # 5. remaining qualified xml ids and module names
        text = re.sub(r'\b(%s)\.(?=[A-Za-z_])(?!(?:css|scss|js|xml|png|jpg|svg)\b)' % mods, TECH + '.', text)
        text = re.sub(r'\b(%s)\b(?!\.(?:css|scss|js|xml|png|jpg|svg))' % mods, TECH, text)
        if text != orig:
            path.write_text(text)


def patch():
    d = DST
    # bi_subtask (OPL-1): Community project.task already has parent_id/child_ids.
    for f in [d / 'activity/models/mail_activity.py', d / 'activity/views/all_activity_done_view.xml']:
        sub(f, "task_parent_id", "parent_id", 0)
    text = (d / 'erp_services/views/project_task_views.xml').read_text()
    new = re.sub(r'\s*<record id="[^"]+" model="ir.ui.view">(?:(?!</record>).)*?bi_subtask\..*?</record>', '', text, flags=re.S)
    if new == text or 'bi_subtask' in new:
        raise SystemExit('patch failed: bi_subtask view')
    (d / 'erp_services/views/project_task_views.xml').write_text(new)
    # Single-module install: project.task.type.init() creates stages before the
    # res_users columns of this same module exist. Defer it to post_init_hook.
    sub(d / 'erp_services/models/project_task.py', '''    def init(self):
        self._erp_service_ensure_default_stages()''', '''    def init(self):
        self.env.cr.execute("SELECT column_name FROM information_schema.columns WHERE table_name = 'res_users'")
        columns = {row[0] for row in self.env.cr.fetchall()}
        needed = {name for name, field in self.env['res.users']._fields.items() if field.store and field.column_type}
        if not needed <= columns:
            return  # fresh install: co_erp_tally post_init_hook runs init() again
        self._erp_service_ensure_default_stages()''')
    # Fresh install: the table does not exist yet when _auto_init adds columns.
    sub(d / 'tally/models/tally_ledger_report.py', '''            if not column_exists(cr, self._table, col):''',
        '''            if table_exists(cr, self._table) and not column_exists(cr, self._table, col):''')
    sub(d / 'tally/models/tally_ledger_report.py', 'from odoo.tools.sql import column_exists, create_column\n',
        'from odoo.tools.sql import column_exists, create_column, table_exists\n')
    # The done-activity form has no create shortcut buttons: that hide view's
    # xpath can never match and breaks every activity form action.
    f = d / 'erp_services/models/mail_activity_shortcut_hides.py'
    text = f.read_text()
    new = re.sub(r'\n    \{\n        "xml_name": "done_mail_activity_hide_create_shortcuts",.*?\n    \},', '', text, count=1, flags=re.S)
    if new == text:
        raise SystemExit('patch failed: shortcut hides')
    f.write_text(new)
    # Enterprise-only view modes (gantt, map) break actions on Community.
    for f in d.rglob('*.xml'):
        text = f.read_text()
        new = re.sub(r'(<field name="view_mode">)([^<]*)(</field>)',
                     lambda m: m.group(1) + ','.join(v for v in m.group(2).split(',') if v.strip() not in ('gantt', 'map', 'cohort', 'grid')) + m.group(3), text)
        if new != text:
            f.write_text(new)
    # document.transmission belongs to the private cpabooks_navbar: optional.
    sub(d / 'erp_services/models/erp_service_dashboard_pipeline.py',
        '        dt_rows = self.env["document.transmission"]\n',
        '        dt_rows = self.env["document.transmission"] if "document.transmission" in self.env else self.env["res.partner"].browse()\n')
    # Odoo 14 bundles cannot read "file.js?v=..." asset urls.
    for f in d.rglob('*.xml'):
        text = f.read_text()
        new = re.sub(r'''((?:src|href)="/%s/static/[^"?]+)\?v=[^"]*"''' % TECH, r'\1"', text)
        if new != text:
            f.write_text(new)
    # Source typo (file is not in any asset bundle, but CI runs node --check).
    sub(d / 'static/erp_services/src/js/forecast_income_grouped_list.js',
        "['display_type', '=', false)].concat(", "['display_type', '=', false]].concat(")
    # sh_pdc (OPL-1)
    sub(d / 'sequences/models/__init__.py', 'from . import pdc_voucher\n', '')
    # account_dynamic_reports (OPL-1) / account_reports (Enterprise): optional
    f = d / 'tally/models/tally_kanban.py'
    text = f.read_text()
    text = re.sub(r"return self\.env\.ref\('((?:account_dynamic_reports|account_reports)\.[a-z_]+)'\)\.read\(\)\[0\]",
                  r"return self._co_optional_action('\1')", text)
    text = text.replace('    def trial_balance(self):', '''    def _co_optional_action(self, xmlid):
        action = self.env.ref(xmlid, raise_if_not_found=False)
        if not action:
            from odoo.exceptions import UserError
            raise UserError(_('This report needs the optional module "%s", which is not installed.') % xmlid.split('.')[0])
        return action.sudo().read()[0]

    def trial_balance(self):''', 1)
    if '_co_optional_action' not in text or 'self.env.ref(\'account_dynamic' in text:
        raise SystemExit('patch failed: tally_kanban')
    if not re.search(r'^from odoo import .*\b_\b', text, re.M):
        text = re.sub(r'^from odoo import ', 'from odoo import _, ', text, count=1, flags=re.M)
    f.write_text(text)


REF_RE = re.compile(r'''(?:\b(?:ref|inherit_id|parent|action|t-call|groups)=["']|%\(|ref\(['"])([A-Za-z0-9_.,]+)''')
DEF_RE = re.compile(r'<(?:record|template|menuitem|report|act_window)\b[^>]*?\bid="([A-Za-z0-9_.]+)"')


def sort_data(data):
    """Stable order where a file loads after the files defining ids it references.

    Several source manifests list a view before the view it inherits; that only
    works on databases that were upgraded, never on a fresh install.
    """
    def norm(xid):
        return xid.split('.', 1)[1] if xid.startswith(TECH + '.') else (None if '.' in xid else xid)
    defs, refs = {}, {}
    for f in data:
        text = re.sub(r'<!--.*?-->', '', (DST / f).read_text(), flags=re.S)
        if f.endswith('.csv'):
            own = {l.split(',')[0] for l in text.splitlines()[1:] if l.strip()}
            used = set(re.findall(r'\b%s\.([A-Za-z0-9_]+)' % TECH, text))
        else:
            own = {norm(x) for x in DEF_RE.findall(text)} - {None}
            used = set()
            for group in REF_RE.findall(text):
                used.update(filter(None, (norm(x.strip()) for x in group.split(','))))
        refs[f] = used - own
        for xid in own:
            defs.setdefault(xid, f)
    out, placed, pending = [], set(), list(data)
    while pending:
        for f in pending:
            needs = {defs[x] for x in refs[f] if x in defs} - {f}
            if needs <= placed:
                break
        else:
            f = pending[0]  # cycle: keep manifest order
        pending.remove(f)
        placed.add(f)
        out.append(f)
    return out


def write_root():
    hooks, init = [], []
    for mod, part in PARTS:
        m = manifest(mod)
        if m.get('pre_init_hook') or m.get('post_init_hook'):
            hooks.append((part, m.get('pre_init_hook'), m.get('post_init_hook')))
    (DST / '__init__.py').write_text(
        '# -*- coding: utf-8 -*-\n'
        + ''.join('from . import %s\n' % p for _, p in PARTS)
        + '\n\ndef pre_init_hook(cr):\n'
        + ''.join('    %s.%s(cr)\n' % (p, pre) for p, pre, _ in hooks if pre)
        + '\n\ndef post_init_hook(cr, registry):\n'
        + '    from odoo import api, SUPERUSER_ID\n'
        + "    api.Environment(cr, SUPERUSER_ID, {})['project.task.type'].init()\n"
        + ''.join('    %s.%s(cr, registry)\n' % (p, post) for p, _, post in hooks if post))

    depends, data, qweb, ext = [], [], [], set()
    for mod, part in PARTS:
        m = manifest(mod)
        for dep in m.get('depends', []):
            if dep not in PART_OF and dep not in DROPPED and dep not in depends:
                depends.append(dep)
        for f in m.get('data', []):
            if str(Path(f)) not in DROP_FILES.get(part, []):
                data.append('%s/%s' % (part, f))
        for f in m.get('qweb', []):
            qweb.append(f.replace('static/', 'static/%s/' % part, 1))
        ext.update(m.get('external_dependencies', {}).get('python', []))
    # purchase.order / sale_timesheet are used by the sequences / project parts.
    for dep in ('purchase', 'sale_timesheet'):
        if dep not in depends:
            depends.append(dep)
    ext.update({'xlsxwriter'})
    for f in data:
        if not (DST / f).is_file():
            raise SystemExit('missing data file ' + f)
    data = sort_data(data)
    glue = manifest('cpabooks_erp_tally')
    man = {
        'name': 'ERP Services & Tally',
        'summary': 'Tally ERP for Odoo: Tally ledger, voucher register, VAT / FTA VAT report, service contracts, AMC, budget and activities',
        'description': """
ERP Services & Tally for Odoo 14 Community: Tally ERP style accounting,
Tally ledger, voucher register, VAT return, FTA VAT report, service contract,
AMC, project task, activity management and budget forecast in one app.

* Service contracts, billing schedules, projects, tasks and an operational register.
* Activity management: schedule, done activities, dashboards and check lists.
* Document number control for invoices, sales, purchases and pickings.
* Budgets with Feed Data / Load Task, forecasts and monthly views.
* Tally-style ledger, verification, VAT summary and FTA VAT reports.
* One addon: only standard Odoo Community modules are required.
""",
        'version': glue['version'],
        'category': 'Accounting/Accounting',
        'author': 'CPA Books',
        'website': 'https://www.cpabooks.org/',
        'license': 'LGPL-3',
        'price': 0.00,
        'currency': 'USD',
        'live_test_url': 'https://cpabooks.org/contactus?debug=1',
        'support': 'info@cpabooks.org',
        'external_dependencies': {'python': sorted(ext)},
        'depends': depends,
        'data': data,
        'qweb': qweb,
        'images': ['static/description/erp_tally_banner.png'],
        'pre_init_hook': 'pre_init_hook',
        'post_init_hook': 'post_init_hook',
        'installable': True,
        'application': True,
        'auto_install': False,
    }
    (DST / '__manifest__.py').write_text('# -*- coding: utf-8 -*-\n' + pprint.pformat(man, width=100, sort_dicts=False) + '\n')
    desc = DST / 'static' / 'description'
    desc.mkdir(parents=True, exist_ok=True)
    shutil.copy2(SRC / 'cpabooks_erp_services/static/description/icon.png', desc / 'icon.png')
    page = ROOT / 'scripts' / 'co_erp_tally_index.html'
    if page.is_file():
        shutil.copy2(page, desc / 'index.html')
    shutil.copy2(ROOT / 'scripts' / 'co_erp_tally_banner.png', desc / 'erp_tally_banner.png')
    for name in ('LICENSE', 'LICENSE.LESSER'):
        if (ROOT / name).is_file():
            shutil.copy2(ROOT / name, DST / name)


def main():
    copy_parts()
    renames = collect_xml_ids()
    rewrite(renames)
    patch()
    write_root()
    left = [str(p.relative_to(DST)) for p in DST.rglob('*') if p.is_file() and p.suffix in TEXT_EXT
            and re.search(r'\b(%s)\b' % '|'.join(sorted(DROPPED - {'report_xlsx'})), p.read_text())]
    print('built %s, %d renamed ids' % (DST, len(renames)))
    for k, v in sorted(renames.items()):
        print('  rename %s:%s -> %s' % (k[0], k[1], v))
    if left:
        print('WARNING dropped-module names still referenced in:', *left, sep='\n  ')


if __name__ == '__main__':
    main()
