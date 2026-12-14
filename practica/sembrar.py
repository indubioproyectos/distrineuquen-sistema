# Practice data of the day for distri_practica, so every role has something
# to do on arrival. Odoo shell script, run by reiniciar.sh right after the
# golden copy is restored (dates are "today", Argentine time):
#   docker compose run --rm -T odoo odoo shell -d distri_practica --no-http < sembrar.py
# Uses only anonymized customers and the real catalog. Nothing is sent: the
# practice DB has no mail server, no crons and no API tokens.
#
# What it leaves:
#   - Repartidor 1: yesterday's route closed on the phone (the cashier receives
#     it), one visit «transfiere más tarde» (a pending receipt), and today's
#     route ON THE STREET with orders and receipt codes (codes on the landing).
#   - Repartidor 2: today's route assigned, not loaded (Depósito controls it).
#   - Repartidor 3: today's route ON THE STREET with six visits to do, one per
#     case of the «Reparto v2» visit: cash, «paga por transferencia», already
#     paid (invoice paid), a receipt uploaded not credited yet («a confirmar»),
#     a customer with «cuenta corriente» and a plain one.
#   - packed orders without a route (to plan in /rutas), one «lo retira».
#   - approved orders waiting for the packer (/armado).
#   - quotations of the seller waiting for approval (administración).
#   - the practice cashier's box open (/caja).
#   - two transfer receipts (images) waiting for review.
#   - the seller's portfolio (cartera) of practice customers.
#   - «Cliente de práctica» (portal user practica.cliente, the landing's
#     «Hacer un pedido como cliente»): a contact of one anonymized customer
#     with a (fake) phone, a small balance and the account visible to him.
import json
import secrets
import uuid
from datetime import date, datetime, timedelta

from odoo import Command, fields

from odoo.addons.distri_pedido.models.reparto_cliente import today_ar

assert env.cr.dbname == 'distri_practica', env.cr.dbname
ICP = env['ir.config_parameter'].sudo()
assert ICP.get_param('distri_practica.activo') == '1', 'not a practice database'

TAG = 'Práctica'
R = env.ref
U = {k: R('distri_practica.user_' + k) for k in (
    'armador', 'repartidor_1', 'repartidor_2', 'repartidor_3', 'deposito', 'cajero', 'administracion',
    'gerencia', 'vendedor')}
admin, armador, deposito = U['administracion'], U['armador'], U['deposito']
for user in U.values():
    # unusable passwords, new every night: the landing is the only way in
    user.sudo().write({'password': secrets.token_urlsafe(48), 'active': True})
out = {'orders': {}, 'routes': {}}

# ------------------------------------------------------------ customers and products
Partner = env['res.partner'].sudo()
SO = env['sale.order'].sudo()
Zone = env['distri.zona'].sudo()
customers = Partner.search([
    ('customer_rank', '>', 0), ('active', '=', True), ('is_company', '=', True),
    ('name', '=like', '%Cliente ____%'), ('distri_generic_kind', '=', False),
], order='id')
assert len(customers) >= 30, 'few anonymized customers: %d' % len(customers)


def zone_of(partner):
    probe = SO.new({'partner_id': partner.id})
    return probe._distri_route_zone()


by_zone = {}
for partner in customers:
    zone = zone_of(partner)
    if zone:
        by_zone.setdefault(zone.id, Partner)
        by_zone[zone.id] |= partner
assert by_zone, 'no customer has a delivery zone'
zones_sorted = sorted(by_zone, key=lambda z: -len(by_zone[z]))
main_zone = Zone.browse(zones_sorted[0])
other_zone = Zone.browse(zones_sorted[1]) if len(zones_sorted) > 1 else main_zone
pool_main = list(by_zone[main_zone.id])
pool_other = list(by_zone[other_zone.id])

# ------------------------------------------------------------ the practice customer (portal)
# One anonymized customer with a phone and a small balance owed; the portal
# user's own contact becomes a contact of it, so /pedido, «Mi cuenta» and the
# order page show that customer. Kept out of the pools below.
cliente_user = R('distri_practica.user_cliente').sudo()
rng0 = secrets.SystemRandom()
candidates = [p for p in customers
              if p.phone and not p.distri_lista_oculta and not p.distri_alta_estado]
rng0.shuffle(candidates)
practice_customer, practice_balance = None, None
for partner in candidates[:80]:
    balance = partner._distri_statement()['balance']
    if 2000 <= balance <= 120000:
        practice_customer, practice_balance = partner, balance
        break
if not practice_customer:
    practice_customer = candidates[0] if candidates else customers[0]
    practice_balance = practice_customer._distri_statement()['balance']
    print('WARN practice customer without a small balance: %s' % practice_balance)
for pool in (pool_main, pool_other):
    if practice_customer in pool:
        pool.remove(practice_customer)
practice_customer.write({'distri_cuenta_visible': True})
cliente_user.partner_id.write({
    'name': 'Cliente de práctica', 'parent_id': practice_customer.id, 'type': 'contact',
    'phone': practice_customer.phone or '299 555-0998', 'email': False, 'customer_rank': 1,
})
cliente_user.write({'password': secrets.token_urlsafe(48), 'active': True,
                    'distri_debe_cambiar_clave': False})
special = R('distri_pedido.product_venta_sin_detalle', raise_if_not_found=False)
env.cr.execute("""
    SELECT l.product_id FROM sale_order_line l
    JOIN product_product pp ON pp.id = l.product_id AND pp.active
    JOIN product_template t ON t.id = pp.product_tmpl_id
    WHERE t.sale_ok AND t.active AND t.list_price > 0 AND t.type = 'consu'
    GROUP BY l.product_id ORDER BY count(*) DESC, l.product_id LIMIT 40""")
products = env['product.product'].sudo().browse([r[0] for r in env.cr.fetchall()])
if special:
    products -= special.product_variant_ids if special._name == 'product.template' else special
if len(products) < 12:
    products |= env['product.product'].sudo().search([
        ('sale_ok', '=', True), ('list_price', '>', 0), ('type', '=', 'consu')], limit=40)
products = products[:24]
assert len(products) >= 8, 'few products'
rng = secrets.SystemRandom()


def lines(n, qtys=(1, 2, 3, 6, 12)):
    picked = rng.sample(list(products), n)
    vals = []
    for product in picked:
        tmpl = product.product_tmpl_id
        unit = (tmpl.uom_ids[:1] if 'uom_ids' in tmpl._fields else tmpl.uom_id) or tmpl.uom_id
        vals.append(Command.create({'product_id': product.id, 'product_uom_qty': rng.choice(qtys),
                                    'product_uom_id': unit.id}))
    return vals


def order(key, partner, n=3, seller=None, date=None, qtys=(1, 2, 3, 6, 12), **extra):
    vals = {
        'partner_id': partner.id,
        'order_line': lines(n, qtys),
        'user_id': (seller or partner.user_id or admin).id,
    }
    if partner.property_product_pricelist:
        vals['pricelist_id'] = partner.property_product_pricelist.id
    if date:
        vals['date_order'] = date
    vals.update(extra)
    o = SO.with_user(seller or admin).create(vals).sudo()
    if seller:
        o.distri_wa_state = 'staff'
    out['orders'][key] = o
    return o


def approve(o):
    o.with_user(admin).action_confirm()


def pack(o, bultos=2):
    p = o.with_user(armador).sudo()
    err = p.distri_tomar()
    assert not err, (o.name, err)
    err = p.distri_terminar(bultos)
    assert not err, (o.name, err)
    o._distri_ensure_receipt_code()


def ev(route, kind, payload):
    return {'uuid': str(uuid.uuid4()), 'type': kind, 'route_id': route.id,
            'captured_at': fields.Datetime.now().strftime('%Y-%m-%dT%H:%M:%S.000Z'),
            'payload': payload}


def sync(user, events):
    res = env['distri.sync.event'].sudo().process_batch(user, events)
    bad = [r for r in res if r.get('status') != 'ok']
    assert not bad, bad
    return res


def visit(stop, **kw):
    payload = {'visit_uuid': str(uuid.uuid4()), 'stop_id': stop.id, 'outcome': 'delivered',
               'returns_answer': 'none', 'returns': [], 'code': '', 'without_code': True,
               'cash': 0, 'transfer': 'no', 'sent_to_vendor': None, 'no_payment': False,
               'comment': ''}
    payload.update(kw)
    return payload


today = today_ar()
yesterday = today - timedelta(days=1)
yday_morning = datetime.combine(yesterday, datetime.min.time()) + timedelta(hours=11)  # 08:00 AR
Route = env['distri.route'].sudo()
d1, d2, d3 = U['repartidor_1'], U['repartidor_2'], U['repartidor_3']

# ------------------------------------------------------------ ids never repeat across resets
# Every night restores the same golden copy, so without this the day's routes
# got the SAME ids every day (e.g. route 130 for practica.repartidor1). The
# driver app keeps its phone state in IndexedDB keyed by those ids
# (static/src/reparto/app3.js: "u:<uid>:local:<route_id>", "u:<uid>:route:<id>"
# and outbox keys "visit:<stop_id>", "load:<stop_id>", "arrive:<stop_id>",
# "receipt:<stop_id>"): a phone that used route 130 on an earlier day kept its
# old local state (visits saved, route closed) and the visits looked frozen.
# Deterministic per-day jump: the sequences start at least at
# <days since 2026-01-01> * 100000, so each day uses its own id range
# (int4 ids: room for ~58 years). Sequences are not transactional: done first.
ID_EPOCH = date(2026, 1, 1)
ID_DAY_STEP = 100000
id_floor = (today - ID_EPOCH).days * ID_DAY_STEP
for table in ('distri_route', 'distri_route_stop'):
    env.cr.execute("SELECT pg_get_serial_sequence(%s, 'id')", (table,))
    seq = env.cr.fetchone()[0]
    env.cr.execute("SELECT setval(%%s, greatest((SELECT last_value FROM %s), %%s))" % seq,
                   (seq, id_floor))
    out.setdefault('id_floor', {})[table] = env.cr.fetchone()[0]

# «Caja v2» (flags.sql) books cash shortfalls to «Deudores varios»: create it
# now like scripts/correcciones/v129_27_activar_caja_v2.sh does
try:
    with env.cr.savepoint():
        from odoo.addons.distri_pedido.models.caja_v2 import caja_v2_on, debt_account
        if caja_v2_on(env):
            debt_account(env, env.company)
except Exception as exc:
    print('WARN «Deudores varios» not created: %r' % (exc,))

# ------------------------------------------------------------ yesterday: route closed, to receive
y_orders = [order('ayer_%d' % i, pool_main.pop(0), n=3, date=yday_morning) for i in range(3)]
for o in y_orders:
    approve(o)
    pack(o)
r_y = Route.create({'driver_id': d1.id, 'date': yesterday, 'trip': '1',
                    'zone_ids': [Command.set(main_zone.ids)]})
r_y._add_orders(SO.browse([o.id for o in y_orders]))
sync(d1, [ev(r_y, 'load', {'stop_id': s.id, 'loaded': True}) for s in r_y.stop_ids])
r_y.stop_ids.with_user(deposito).action_dispatch_check()
sync(d1, [ev(r_y, 'depart', {})])
s_a, s_b, s_c = r_y.stop_ids.sorted('sequence')
cash_b = round(s_b.order_id.amount_total, -1)
sync(d1, [ev(r_y, 'visit', visit(s_a, transfer='yes', transfer_amount=s_a.order_id.amount_total, receipt_answer='not_yet', comment='Transfirió, manda el comprobante después')),
          ev(r_y, 'visit', visit(s_b, cash=cash_b, comment='Pagó en efectivo')),
          ev(r_y, 'visit', visit(s_c, no_payment=True, comment='Paga la semana que viene')),
          ev(r_y, 'close', {})])
out['routes']['ayer'] = r_y

# ------------------------------------------------------------ today: route 1 on the street
t1 = [order('ruta1_%d' % i, pool_main.pop(0), n=rng.choice((3, 4))) for i in range(4)]
for o in t1:
    approve(o)
    pack(o, bultos=rng.choice((1, 2, 3)))
r1 = Route.with_user(admin).create({'driver_id': d1.id, 'date': today, 'trip': '1',
                                    'zone_ids': [Command.set(main_zone.ids)]})
r1._add_orders(SO.browse([o.id for o in t1]))
sync(d1, [ev(r1, 'load', {'stop_id': s.id, 'loaded': True}) for s in r1.stop_ids])
r1.stop_ids.with_user(deposito).action_dispatch_check()
sync(d1, [ev(r1, 'depart', {})])
out['routes']['hoy_1'] = r1

# ------------------------------------------------------------ today: route 3 on the street, v2 cases
# Six pending visits, one per case of the «Reparto v2» visit screen. Small
# quantities so the amounts are realistic to collect in cash.
cases = {}
t3 = [order('ruta3_%d' % i, pool_main.pop(0), n=rng.choice((2, 3)), qtys=(1, 2, 3)) for i in range(6)]
o_cash, o_transfer, o_paid, o_confirm, o_cc, o_plain = t3
o_transfer.distri_comentario = 'Pago por transferencia cuando llega el pedido'
partner_cc = o_cc.partner_id.commercial_partner_id
partner_cc.distri_cuenta_corriente = True
for o in t3:
    approve(o)
    pack(o, bultos=rng.choice((1, 2)))
r3 = Route.with_user(admin).create({'driver_id': d3.id, 'date': today, 'trip': '1',
                                    'zone_ids': [Command.set(main_zone.ids)]})
r3._add_orders(SO.browse([o.id for o in t3]))
sync(d3, [ev(r3, 'load', {'stop_id': s.id, 'loaded': True}) for s in r3.stop_ids])
r3.stop_ids.with_user(deposito).action_dispatch_check()
sync(d3, [ev(r3, 'depart', {})])


def receipt_message(o, i):
    """A receipt image the customer uploaded from the order page."""
    from odoo.addons.distri_pedido.tests import receipt_images as ri
    partner = o.partner_id.commercial_partner_id
    png, _extra = ri.mercado_pago({
        'amount': o.amount_total, 'operation': '98%010d' % rng.randrange(10 ** 10),
        'date': fields.Datetime.now() - timedelta(hours=1), 'payer_name': partner.name.upper(),
        'payer_cuit': (partner.vat or '20900000001').replace('-', ''),
        'payer_cvu': '%022d' % (10 ** 21 + partner.id), 'dest_name': 'Distri Neuquén Práctica',
        'dest_cuit': ri.cuit_with_check('30', 1), 'dest_cvu': '0000003100000000000000',
        'dest_alias': 'PRACTICA.DISTRI.NQN'})
    att = env['ir.attachment'].sudo().create({
        'name': 'comprobante-ruta3-%d.png' % i, 'raw': png, 'mimetype': 'image/png'})
    return env['distri.whatsapp.message'].sudo().create({
        'wa_message_id': 'wamid.PRACTICA-R3-%s-%d' % (today.isoformat(), i), 'direction': 'in',
        'message_type': 'image', 'media_mime_type': 'image/png', 'media_state': 'done',
        'attachment_id': att.id, 'distri_partner_id': partner.id,
        'distri_customer_order_id': o.id, 'body': 'Te paso el comprobante'})


def card(o, msg, state):
    credited = state == 'confirmed'
    return env['distri.mp.collection'].sudo().create({
        'kind': 'verify', 'amount': o.amount_total, 'date': fields.Datetime.now(),
        'partner_id': o.partner_id.commercial_partner_id.id, 'state': state, 'receipt_id': msg.id,
        'credited_at': fields.Datetime.now() if credited else False,
        'credited_by_id': admin.id if credited else False,
        'audit_state': 'pendiente' if credited else False})


# already paid: the invoice paid by transfer (bank journal) + its credited receipt
try:
    with env.cr.savepoint():
        invoices = o_paid._distri_facturas_emitidas()
        bank = env['account.journal'].sudo().search(
            [('type', '=', 'bank'), ('company_id', '=', o_paid.company_id.id)], limit=1)
        if invoices and bank:
            env['account.payment.register'].sudo().with_context(
                active_model='account.move', active_ids=invoices.ids).create(
                {'journal_id': bank.id, 'payment_date': today}).action_create_payments()
        card(o_paid, receipt_message(o_paid, 1), 'confirmed')
        stop = r3.stop_ids.filtered(lambda s: s.order_id == o_paid)
        if not stop._app_payments()['paid']:
            raise ValueError('not paid: %s' % stop._app_payments())
        cases[o_paid.id] = 'Ya pagó por transferencia'
except Exception as exc:
    print('WARN route 3 «ya pagado» not prepared: %r' % (exc,))
# a receipt uploaded from the order page, not credited yet: «Ya estaba pagado · a confirmar»
try:
    with env.cr.savepoint():
        card(o_confirm, receipt_message(o_confirm, 2), 'draft')
        stop = r3.stop_ids.filtered(lambda s: s.order_id == o_confirm)
        if not stop._app_payments()['to_confirm']:
            raise ValueError('not to confirm: %s' % stop._app_payments())
        cases[o_confirm.id] = 'Mandó comprobante, sin acreditar'
except Exception as exc:
    print('WARN route 3 «a confirmar» not prepared: %r' % (exc,))
cases.update({o_cash.id: 'Paga en efectivo', o_transfer.id: 'Paga por transferencia',
              o_cc.id: 'Cuenta corriente: puede pagar una parte', o_plain.id: 'Entrega común'})
# the landing shows the case next to each receipt code
ICP.set_param('distri_practica.casos', json.dumps({str(k): v for k, v in cases.items()},
                                                  ensure_ascii=False))
out['routes']['hoy_3'] = r3

# ------------------------------------------------------------ today: route 2 assigned, not loaded
t2 = [order('ruta2_%d' % i, pool_other.pop(0), n=3) for i in range(3)]
for o in t2:
    approve(o)
    pack(o)
r2 = Route.with_user(admin).create({'driver_id': d2.id, 'date': today, 'trip': '1',
                                    'zone_ids': [Command.set(other_zone.ids)]})
r2._add_orders(SO.browse([o.id for o in t2]))
out['routes']['hoy_2'] = r2

# ------------------------------------------------------------ packed, without a route
# These stay at the depot for the practice dispatcher to plan by hand. With
# the automatic pre-assignment on (19.0.1.129.115+, flags.sql), packing them
# schedules a recompute (129.115: after the commit, inside this shell; 129.116:
# the cron, when odoo-practica starts) that put one of them on a new route
# (M7, 14/12/2026). Marked «Ruta elegida a mano» (distri_preassign_manual):
# the rule never moves them, so the case stays as is. A pause would not do:
# 129.116's cron places them the moment the pause is lifted.
unrouted = SO.browse()
for i in range(3):
    o = order('armado_sin_ruta_%d' % i, pool_main.pop(0), n=3)
    approve(o)
    pack(o)
    unrouted |= o
o = order('retira', pool_main.pop(0), n=2, distri_entrega='retira')
approve(o)
pack(o, bultos=1)
unrouted |= o
if 'distri_preassign_manual' in SO._fields:
    unrouted.write({'distri_preassign_manual': True})

# ------------------------------------------------------------ approved, waiting for the packer
for i in range(5):
    o = order('para_armar_%d' % i, (pool_main if i % 2 else pool_other).pop(0), n=rng.choice((3, 4, 5)))
    approve(o)

# ------------------------------------------------------------ the seller: portfolio + quotations
seller = U['vendedor']
cartera = env['res.partner.category'].sudo().search([('name', '=', 'Cartera de práctica')], limit=1) \
    or env['res.partner.category'].sudo().create({'name': 'Cartera de práctica'})
mine = Partner.browse([p.id for p in (pool_main[:10] + pool_other[:5])])
mine.write({'category_id': [Command.link(cartera.id)], 'user_id': seller.id})
seller.sudo().etiqueta_cartera_id = cartera
for i, partner in enumerate(mine[:2]):
    order('para_aprobar_%d' % i, partner, n=3, seller=seller)

# ------------------------------------------------------------ the cashier's box
caja = env['distri.caja'].with_user(U['cajero']).open_session('50000', note='Caja de práctica')
out['caja'] = caja

# ------------------------------------------------------------ transfer receipts to review
receipts = []
try:
  with env.cr.savepoint():
      from odoo.addons.distri_pedido.tests import receipt_images as ri
      Msg = env['distri.whatsapp.message'].sudo()
      now = fields.Datetime.now()
      for i, partner in enumerate(mine[2:4], start=1):
          amount = float(round(rng.uniform(8000, 60000), -2))
          data = {
              'amount': amount, 'operation': '99%010d' % rng.randrange(10 ** 10),
              'date': now - timedelta(hours=3 + i),
              'payer_name': partner.name.upper(), 'payer_cuit': (partner.vat or '20900000001').replace('-', ''),
              'payer_cvu': '%022d' % (10 ** 21 + partner.id),
              'dest_name': 'Distri Neuquén Práctica', 'dest_cuit': ri.cuit_with_check('30', 1),
              'dest_cvu': '0000003100000000000000', 'dest_alias': 'PRACTICA.DISTRI.NQN',
          }
          png, _extra = ri.mercado_pago(data)
          wa = '549299555%04d' % (9000 + i)
          msg = Msg.create({
              'wa_message_id': 'wamid.PRACTICA-%s-%d' % (today.isoformat(), i), 'direction': 'in',
              'wa_id': wa, 'profile_name': partner.name, 'message_type': 'image',
              'body': 'Te paso el comprobante', 'timestamp': now - timedelta(hours=i),
              'media_mime_type': 'image/png',
          })
          att = env['ir.attachment'].sudo().create({
              'name': 'comprobante-practica-%d.png' % i, 'raw': png, 'mimetype': 'image/png',
              'res_model': msg._name, 'res_id': msg.id})
          msg.write({'attachment_id': att.id, 'media_state': 'done'})
          receipts.append(msg.id)
except Exception as exc:  # receipts are a nice-to-have; the rest of the day must stay
    print('WARN receipts not created: %r' % (exc,))

env.flush_all()
summary = {
    'today': str(today),
    'orders': {k: [o.name, o.state, o.distri_armado] for k, o in out['orders'].items()},
    'routes': {k: [r.id, r.name, r.state, len(r.stop_ids),
                   len(r.stop_ids.filtered(lambda s: s.state == 'pending'))]
               for k, r in out['routes'].items()},
    'caja': [caja.id, caja.state],
    'receipts': receipts,
    'cliente': [cliente_user.login, practice_customer.name, round(practice_balance or 0, 2)],
    'codes_on_route_1': len([s for s in r1.stop_ids if s.order_id.distri_receipt_code]),
    'route_3_cases': sorted(cases.values()),
    'id_floor': out.get('id_floor'),
    'unrouted_manual': sum(unrouted.mapped('distri_preassign_manual'))
    if 'distri_preassign_manual' in SO._fields else None,
    'promises_pending': env['distri.promised.transfer'].sudo().search_count([('state', '=', 'pending')])
    if 'state' in env['distri.promised.transfer']._fields else None,
}
print('SEMBRADO ' + json.dumps(summary, ensure_ascii=False, default=str))
env.cr.commit()
print('COMMITTED')
