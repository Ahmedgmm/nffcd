"""One-time moves of the old scattered committee data into the committee engine.

Used by the modules' post-migrate scripts and by the migration tests. Every function is a no-op when the
old tables/columns are gone, so running twice is safe.
"""
from odoo.tools.sql import column_exists, table_exists

MIGRATION_CONTEXT = {"citadel_committee_migration": True, "tracking_disable": True, "mail_notrack": True}


def _committee(env, committee_type, company_id, employee_ids, name, chairman_id=False, secretary_id=False,
               scope="document", cache=None):
    """Find (same type, company, members, chairman) or create an active committee for old data."""
    employee_ids = sorted(set(employee_ids))
    key = (committee_type, company_id, tuple(employee_ids), chairman_id or False, secretary_id or False)
    if cache is not None and key in cache:
        return cache[key]
    Committee = env["citadel.committee"].with_context(MIGRATION_CONTEXT)
    committee = Committee.create({
        "name": name, "committee_type": committee_type, "company_id": company_id, "scope": scope,
        "member_ids": [(6, 0, employee_ids)], "chairman_id": chairman_id or False,
        "secretary_id": secretary_id or False, "min_members": min(3, len(employee_ids)) or 1,
        "note": "نُقلت تلقائياً من البيانات القديمة عند توحيد اللجان.",
    })
    committee.with_context(citadel_committee_change=True).write({"state": "active"})
    if cache is not None:
        cache[key] = committee
    return committee


def _rel(cr, table, left, right):
    if not table_exists(cr, table):
        return {}
    cr.execute('SELECT "%s", "%s" FROM "%s"' % (left, right, table))
    result = {}
    for owner, other in cr.fetchall():
        result.setdefault(owner, []).append(other)
    return result


def _freeze(env, committee, record, **values):
    Decision = env["citadel.committee.decision"].with_context(MIGRATION_CONTEXT)
    values = {key: value for key, value in values.items() if value or key != "date"}
    return Decision.create(dict(values, committee_id=committee.id, res_model=record._name, res_id=record.id))


def _move_thread(cr, old_model, old_id, new_model, new_id):
    cr.execute("UPDATE ir_attachment SET res_model = %s, res_id = %s WHERE res_model = %s AND res_id = %s",
               (new_model, new_id, old_model, old_id))
    cr.execute("UPDATE mail_message SET model = %s, res_id = %s WHERE model = %s AND res_id = %s",
               (new_model, new_id, old_model, old_id))


def _drop(cr, *tables):
    for table in tables:
        cr.execute('DROP TABLE IF EXISTS "%s" CASCADE' % table)


def migrate_authority_committees(env):
    """citadel_authority: pricing committees, PO receipt members, picking receipt members, policy domains."""
    cr = env.cr
    cache = {}
    if table_exists(cr, "citadel_purchase_pricing_committee"):
        members = _rel(cr, "citadel_pricing_committee_employee_rel", "committee_id", "employee_id")
        scans = _rel(cr, "citadel_pricing_committee_attachment_rel", "committee_id", "attachment_id")
        cr.execute("""SELECT id, name, order_id, date, chairman_id, purpose
                        FROM citadel_purchase_pricing_committee ORDER BY id""")
        for old_id, name, order_id, date, chairman_id, purpose in cr.fetchall():
            order = env["purchase.order"].browse(order_id).exists()
            if not order or not members.get(old_id):
                continue
            committee = _committee(env, "pricing", order.company_id.id, members[old_id],
                                   "لجنة تسعير %s" % order.name, chairman_id=chairman_id)
            decision = _freeze(env, committee, order, name=name, date=date, purpose=purpose,
                               signed_attachment_ids=[(6, 0, scans.get(old_id, []))])
            _move_thread(cr, "citadel.purchase.pricing.committee", old_id, decision._name, decision.id)
        _drop(cr, "citadel_pricing_committee_employee_rel", "citadel_pricing_committee_attachment_rel",
              "citadel_purchase_pricing_committee")

    receipt_name = "لجنة الفحص والاستلام %s"
    for order_id, employee_ids in _rel(cr, "citadel_po_receipt_committee_employee_rel", "order_id", "employee_id").items():
        order = env["purchase.order"].browse(order_id).exists()
        if order:
            committee = _committee(env, "receipt", order.company_id.id, employee_ids, receipt_name % order.name, cache=cache)
            cr.execute("UPDATE purchase_order SET citadel_committee_id = %s WHERE id = %s", (committee.id, order.id))
    for picking_id, employee_ids in _rel(cr, "citadel_picking_committee_employee_rel", "picking_id", "employee_id").items():
        picking = env["stock.picking"].browse(picking_id).exists()
        if not picking:
            continue
        committee = _committee(env, "receipt", picking.company_id.id, employee_ids, receipt_name % picking.name, cache=cache)
        cr.execute("UPDATE stock_picking SET citadel_committee_id = %s WHERE id = %s", (committee.id, picking.id))
        picking.invalidate_recordset()
        if picking.state == "done" or picking.citadel_authority_request_id:
            # Decided (or sent for decision) with these members: freeze them.
            decision = _freeze(env, committee, picking, purpose="فحص واستلام الكميات الواردة",
                               date=picking.date_done.date() if picking.date_done else False)
            cr.execute("UPDATE stock_picking SET citadel_committee_decision_id = %s WHERE id = %s",
                       (decision.id, picking.id))
    _drop(cr, "citadel_po_receipt_committee_employee_rel", "citadel_picking_committee_employee_rel")
    cr.execute("""UPDATE citadel_authority_policy SET domain = REPLACE(domain, 'citadel_committee_employee_ids', 'citadel_committee_id')
                   WHERE document_type = 'stock_receipt' AND domain LIKE '%%citadel_committee_employee_ids%%'""")
    env.invalidate_all()


def _employee_for(env, user, company):
    """The user's employee in ``company``; created (linked to the user) when HR has none yet."""
    Employee = env["hr.employee"].with_context(active_test=False, **MIGRATION_CONTEXT)
    employee = Employee.search([("user_id", "=", user.id), ("company_id", "=", company.id)], limit=1)
    return employee or Employee.create({"name": user.name, "user_id": user.id, "company_id": company.id})


def migrate_warehouse_committees(env):
    """nffcd_warehouse_Plus: stock count chair (res.users) → count committee; CODING_COMMITTEE role → coding committee."""
    cr = env.cr
    cache = {}
    if column_exists(cr, "nffcd_stock_count", "nffcd_chair_id"):
        cr.execute("SELECT id, nffcd_chair_id FROM nffcd_stock_count WHERE nffcd_chair_id IS NOT NULL ORDER BY id")
        for count_id, user_id in cr.fetchall():
            count = env["nffcd.stock.count"].browse(count_id)
            chair = _employee_for(env, env["res.users"].browse(user_id), count.company_id)
            committee = _committee(env, "count", count.company_id.id, chair.ids, "لجنة الجرد - %s" % chair.name,
                                   chairman_id=chair.id, scope="standing", cache=cache)
            cr.execute("UPDATE nffcd_stock_count SET citadel_committee_id = %s WHERE id = %s", (committee.id, count_id))
            if count.state in ("pending", "done"):
                decision = _freeze(env, committee, count, date=count.date, purpose="جرد %s" % count.location_id.display_name)
                cr.execute("UPDATE nffcd_stock_count SET citadel_committee_decision_id = %s WHERE id = %s",
                           (decision.id, count_id))
        cr.execute("ALTER TABLE nffcd_stock_count DROP COLUMN nffcd_chair_id")
    roles = env["citadel.authority.role"].with_context(active_test=False).search([
        ("code", "=", "CODING_COMMITTEE"), ("resolver", "!=", "document")])
    for role in roles:
        users = role.user_ids if role.resolver == "users" else role.group_id.all_user_ids
        users = users.filtered(lambda user: user.active and not user.share and role.company_id in user.company_ids)
        employees = env["hr.employee"]
        for user in users:
            employees |= _employee_for(env, user, role.company_id)
        if employees and not env["citadel.committee"]._citadel_standing("coding", role.company_id):
            _committee(env, "coding", role.company_id.id, employees.ids, "لجنة التكويد", scope="standing")
        role.write({"resolver": "document", "group_id": False, "user_ids": [(5, 0, 0)],
                    "description": "أعضاء لجنة التكويد الدائمة للجهة (الصلاحيات ← اللجان)؛ يكفي اعتماد عضو واحد."})
    env.invalidate_all()


def migrate_eng_committees(env):
    """nffcd_manufacturing_Plus: project ``nffcd_eng_committee_ids`` → eng-receipt committee (frozen if received)."""
    cr = env.cr
    for project_id, employee_ids in _rel(cr, "hr_employee_project_project_rel", "project_project_id", "hr_employee_id").items():
        project = env["project.project"].browse(project_id).exists()
        if not project:
            continue
        company = project.company_id or env["hr.employee"].browse(employee_ids[0]).company_id
        committee = _committee(env, "eng_receipt", company.id, employee_ids, "لجنة استلام %s" % project.name)
        cr.execute("UPDATE project_project SET citadel_committee_id = %s WHERE id = %s", (committee.id, project_id))
        if project.nffcd_eng_stage in ("initial", "final", "delivered"):
            decision = _freeze(env, committee, project, date=project.nffcd_eng_initial_date,
                               purpose="الاستلام الابتدائي للأعمال")
            cr.execute("UPDATE project_project SET citadel_committee_decision_id = %s WHERE id = %s",
                       (decision.id, project_id))
    _drop(cr, "hr_employee_project_project_rel")
    env.invalidate_all()


def migrate_alternatives_committees(env):
    """Purchasing_alternatives: comparison members + chairman → award committee (frozen once decided)."""
    cr = env.cr
    members = _rel(cr, "purchase_alternative_committee_employee_rel", "comparison_id", "employee_id")
    chairmen = {}
    if column_exists(cr, "purchase_alternative_comparison", "citadel_chairman_employee_id"):
        cr.execute("SELECT id, citadel_chairman_employee_id FROM purchase_alternative_comparison "
                   "WHERE citadel_chairman_employee_id IS NOT NULL")
        chairmen = dict(cr.fetchall())
    cache = {}
    for comparison_id, employee_ids in members.items():
        comparison = env["purchase.alternative.comparison"].browse(comparison_id).exists()
        if not comparison:
            continue
        chairman = chairmen.get(comparison_id) if chairmen.get(comparison_id) in employee_ids else False
        committee = _committee(env, "award", comparison.company_id.id, employee_ids, "لجنة البت %s" % comparison.name,
                               chairman_id=chairman, cache=cache)
        cr.execute("UPDATE purchase_alternative_comparison SET citadel_committee_id = %s WHERE id = %s",
                   (committee.id, comparison_id))
        comparison.invalidate_recordset()
        if comparison.state != "draft" or comparison.citadel_authority_request_id or comparison.decision_type:
            decision = _freeze(env, committee, comparison, purpose="البت والمفاضلة بين العروض")
            cr.execute("UPDATE purchase_alternative_comparison SET citadel_committee_decision_id = %s WHERE id = %s",
                       (decision.id, comparison_id))
    _drop(cr, "purchase_alternative_committee_employee_rel", "hr_employee_purchase_alternative_committee_wizard_rel")
    if table_exists(cr, "purchase_alternative_committee_wizard"):
        cr.execute("DELETE FROM purchase_alternative_committee_wizard")  # old transient rows (members picked by hand)
    if column_exists(cr, "purchase_alternative_comparison", "citadel_chairman_employee_id"):
        cr.execute("ALTER TABLE purchase_alternative_comparison DROP COLUMN citadel_chairman_employee_id")
    cr.execute("""UPDATE citadel_authority_policy SET domain = REPLACE(domain, 'citadel_committee_employee_ids', 'citadel_committee_id')
                   WHERE document_type = 'purchase_alternative' AND domain LIKE '%%citadel_committee_employee_ids%%'""")
    env.invalidate_all()
