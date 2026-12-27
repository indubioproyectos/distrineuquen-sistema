# distri_pedido — changelog

Moved verbatim from the comments of `__manifest__.py` (19.0.1.129.89):
Odoo 19 ignores a manifest over 102,400 characters, so the per-version
notes live here. Oldest first; add each new version at the bottom.

## Notes on `depends`

website_sale aporta `is_published` en product.template, que es el  
interruptor visible/oculto del catalogo. Sin declararlo, al instalar  
el campo todavia no existe y la vista no valida.  
purchase: el rol Gerencia carga compras (security/grupos.xml implica  
purchase.group_purchase_user); sin declararlo, instalar en una base  
vacia falla.  
auth_signup / auth_oauth (19.0.1.92.0): resellers sign up alone, with  
their email or Google (models/alta_revendedor.py). Updating the module  
installs auth_oauth; its Google provider stays disabled until the owner  
pastes the client id. 19.0.1.93.0: that signup is private, by invitation  
link only (migrations/19.0.1.93.0 creates the secret code).

## Note that sat before `"web.assets_frontend_lazy": [` in the manifest

ver el comentario dentro del archivo: cambia el hash de la URL del  
paquete para esquivar un 502 que quedo cacheado en Cloudflare

## Note that sat before `"post_init_hook": "post_init_hook",` in the manifest

19.0.1.129.26 (#109): R- remitos and no Odoo.com login on a fresh install

## 19.0.1.94.0

19.0.1.94.0: the Distrineuquén kit (static/src/kit, controllers/kit.py,  
views/kit.xml) and /armado redesigned on it; sale.order.line gets  
distri_listo (the packer's «Listo» tick, a plain new column).

## 19.0.1.95.0

19.0.1.95.0: the legacy pages save without stacking browser history  
(static/src/js/sin_historial.js, models/ir_http.py) and the new DN mark  
(static/src/img/iconos/dn-logo.svg, navy). No migration needed.

## 19.0.1.96.0

19.0.1.96.0 (audit 2026-11-17 F1/F2/F9): /pedido/enviar requires the  
page's fields on the server too, refuses fractions and caps public  
quantities/totals (data/parametros.xml); an anonymous order is held  
until a customer is assigned (models/revisar.py); armador and reparto  
read no customers nor hidden lists through the API (security/  
reglas.xml); the statement wizard follows the portfolio. No migration.

## 19.0.1.97.0

19.0.1.97.0 (audit 3c, F3, F10): «Caja del día» for the new «Cajero»  
group (models/caja.py, caja_contabilidad.py, controllers/caja.py, page  
/caja on the kit): cash sessions, receiving settlements and other  
users' boxes, outflows, bill count, closing label; the closing writes a  
cash statement that reconciles the cash payments (owner's option B).  
«Conciliación inicial de efectivo» is a wizard run by hand. A case can  
be against a cash session (distri.route.case.caja_id). data/caja.xml:  
bills and account parameters (noupdate). No migration script needed.

## 19.0.1.98.0

19.0.1.98.0 (audit 3b, F5, F6, F13): /armado «Tradicional» (default,  
the order as a WhatsApp message) and «Tarjetas», order «Alfabético»  
(natural) or «Por secciones» (product.category.distri_recorrido),  
per-user preference on res.users; ticks/shortages/finish saved on the  
phone and replayed idempotently (models/armado_offline.py); opening  
an order takes it; «Más tarde» keeps the marks. Customer comment and  
depot note on the order (/pedido, armado, revisar, driver stop);  
«Mi vendedor es» (models/vendedor_web.py, data/vendedores_web.xml).  
«Ajustes» gear on every custom page (views/kit.xml dn_ajustes,  
static/src/kit/ajustes.*): name/role, Salir, letter size, install,  
armado view. New columns get their defaults: no migration needed.

## 19.0.1.99.0

19.0.1.99.0 (audit F7, F12, F4, F14, F15, F16, 3a steps 1-2, red  
invoices): the receipt code exists from the moment the customer places  
the order and shows on the confirmation and his order page; wrong codes  
lock it after distri_pedido.codigo_recibido_intentos (staff unlock).  
«Subir comprobante» (/comprobantes, models/comprobante_subir.py) and  
«Compartir con Distri» (share_target of the /tablero manifest); PDF  
also from the driver's app. /cobro asks before an amount over the  
debt. Red invoices are FIFO (estado_cuenta.mark_owed_fifo); the review  
marks are only a note. No migration needed (orders with a code from  
before keep only its hash: «Nuevo código de recibido» shows one).

## 19.0.1.100.0

19.0.1.100.0 (owner reports on /comprobantes): optional «Importe» per  
file (distri_amount_typed; used when the reading has none, a different  
reading stays and is flagged «Cargado: $ X · leído: $ Y»), «Girar» per  
photo and EXIF orientation applied before the reading (duplicates  
still by the original bytes), «Girar» for administración on the  
receipt form and the board card, «Ver comprobante» (/comprobantes/<id>)  
and «Mis comprobantes» (/comprobantes/mios, last 30 days). New columns  
only: no migration needed.

## 19.0.1.103.0

19.0.1.103.0 (audit WhatsApp Web 2026-11-18, 3a step 3): «Pegar número»  
in «WhatsApp del cliente», on the order and «Pedidos para revisar», and  
in «Asignar cliente» (models/pegar_numero.py, views/pegar_numero.xml);  
the phone search of «Asignar cliente» compares the 10 national digits  
(asignar_cliente._distri_clientes_por_telefono); «Copiar código»  
(static/src/js/copiar_codigo.*). The customer uploads his transfer  
receipt from /pedido/<token> (models/comprobante_cliente.py,  
views/comprobante_cliente.xml). «Salida de caja» takes a PDF too  
(distri.caja.movimiento.document). «Cliente nuevo» in /cobro: a  
provisional customer with the cash «a cuenta», confirmed or merged by  
administración from /caja, the cash closing forms and Cobros › Clientes  
nuevos a confirmar (models/cliente_provisorio.py). New columns only: no  
migration.

## 19.0.1.104.0

19.0.1.104.0 (owner decisions 17/11/2026, website phase 1): the public  
site «/» (controllers/sitio.py, views/sitio.xml, static/src/sitio/):  
DN header, cover, who we are, catalog categories and brands (Red Point,  
Master and Kiel first; owner review 18/11/2026), how to order, delivery zones  
(distri.zona), contact and the tobacco legal notice. /revendedor  
without its code is the public «Quiero ser revendedor» page (the  
signup stays invitation-only). Odoo's sample /terms leaves the  
sitemap. migrations/19.0.1.104.0: the website domain moves from the  
old piadevs host to web.base.url (robots.txt said «Disallow: /»).

## 19.0.1.105.0

19.0.1.105.0 (owner request, «Reabrir mi caja»): the cashier reopens  
his own latest closed cash session from /caja with a reason, no  
gerente (same guard: only the latest one and no later or open one);  
the next closing rebuilds the statement, the case and the label and  
REPLACES the previous closing, kept in distri.caja.cierre (models/  
caja.py). «Cajas cerradas» (/caja/cerradas, last 60 days, one session  
read only with its movements, count, case and replaced closings) and  
«Historial de cajas» for gerencia (/caja/historial, every cashier;  
tile on /tablero, menu Caja). New model and columns only: no migration.

## 19.0.1.106.0

19.0.1.106.0 (owner review of the site): new cover, Pexels 10834810  
(static/src/sitio/img/portada2-*, og-distri-neuquen-2.jpg; the files  
of the previous cover stay until this version is installed, since  
static files are served live). «Quiero ser revendedor» becomes «Soy  
distribuidora»: the public /revendedor page addresses only other  
distributors; kiosks and stores order on /pedido. The invitation  
signup (/revendedor?c=...) is unchanged. No migration.

## 19.0.1.107.0

19.0.1.107.0 (owner's pick): cover Pixabay 8914266 (static/src/sitio/img  
portada3-*, og-distri-neuquen-3.jpg; 1280 px at most, the free size).  
On phones the cover is a photo card below the buttons on plain navy (no  
photo behind the text); desktop keeps the card right of the text.  
The v105 cover files are deleted; portada2-* stays until this version  
is installed (static files are served live). No migration.

## 19.0.1.108.0

19.0.1.108.0 (batch 1 of the staff screens moving to the kit, owner-  
approved mockups): «Pedidos para revisar» on the phone (/revisar,  
controllers/revisar.py, views/revisar_app.xml, static/src/revisar/:  
semaphore cards, Retener with its reason, Liberar, Copiar código,  
Abrir chat, Pegar número with the server's reading, Asignar cliente  
through the backend wizard for now) and the new «Inicio» (/tablero on  
the kit: glyph tiles with cheap count badges, the «pedidos en rojo»  
banner, «Tomar un pedido» and «Pedidos para revisar»). New static  
files and sprite symbols only; no new fields, no migration.

## 19.0.1.109.0

19.0.1.109.0 (batch 2, owner-approved mockups): «Depósito» on the phone  
(/deposito, controllers/deposito.py, views/deposito_app.xml,  
static/src/deposito/): today's depot box, «Entrega en depósito» (with  
or without the code, returns, cash / transfer / nothing), «Venta en  
mostrador» and «Cierre de caja depósito», all through the backend's  
own wizard and methods; the depot role's bottom nav (Armado · Despacho  
· Cobro · Entregas, kit.depot_nav) and the «Depósito» tile on /tablero.  
/caja/cierre on the depot PC (>= 1024 px): the day, the bill count and  
the closing in one screen, Enter to the next bill, «Cerrar e imprimir»  
opens the label. Town prefixes «C -» (Cutral Có) and «S -»  
(Senillosa). Owner's decision: the depot cash always goes through a  
cashier: nobody closes a depot box by hand (action_close_depot  
refuses, the backend button is gone); a cashier receives it in /caja  
«Recibir plata» (now also with its returns), or it closes with its own  
cashier's «Caja del día». No new fields, no migration.

## 19.0.1.110.0

19.0.1.110.0 (owner-approved mockup «pc-reparto-planificacion» and the  
print designs of 18/11/2026): «Planificación de rutas» on the PC  
(/rutas, controllers/rutas.py, models/planificacion.py,  
views/rutas_app.xml, static/src/rutas/): the packed orders without a  
route by zone (held ones locked), one column per route of the day,  
drag or «Mover a…» an order between the depot and the routes until the  
route is «Controlado» or leaves (an order ticked on the truck stays),  
reorder by drag, «Nueva ruta» empty waiting for its driver (driver_id  
is no longer required: only NOT NULL is dropped), the driver picked in  
the column. «Hoja de ruta y pagos» and «Remitos» as QWeb PDF reports  
(models/hoja_ruta.py, views/hoja_ruta.xml), from the board, the route  
form and the order's Print menu; the alias holder is the new parameter  
distri_pedido.alias_titular. No new stored fields, no migration.

## 19.0.1.111.0

19.0.1.111.0 (owner-approved mockups «03 Asignar cliente», «04 Pedidos  
de AgilPedido», «04 Cargar pedido de AgilPedido» and «pc-agil-corregir»):  
«Asignar cliente» as a kit screen (/revisar/<id>/asignar,  
controllers/asignar.py, views/asignar_app.xml, static/src/asignar/) on  
the backend wizard's rules (candidates and marks, «Pegar número», the  
verified WhatsApp, «Cliente nuevo», «Asignar y aprobar» / «Solo  
asignar»); /revisar links to it and the v108 bridge (the server action  
action_revisar_asignar_cliente) is gone. «Pedidos de AgilPedido» on the  
kit (/agilpedido, controllers/agilpedido.py, views/agilpedido_app.xml,  
static/src/agilpedido/): the orders that came by WhatsApp, an order's  
lines with «Está bien» / «Corregir producto» and «Aprobar», and «Cargar  
un pedido de AgilPedido» (paste, read, correct and remember, add by  
hand, create the quotation only when nothing is left to fix); from  
1024 px the lines are a table with the correction panel beside it.  
«AgilPedido» tile on /tablero with today's orders. No new stored  
fields, no migration.

## 19.0.1.112.0

19.0.1.112.0 (owner-approved mockups «05 Estado de cuenta» and  
«pc-cuentas-deudores»): the «Cuentas» statement takes a free date range  
besides «Último mes / 3 meses / Todo», shows the period's totals, the  
open «Comprobantes pendientes» and «Pagos a confirmar», «Compartir PDF»  
(the existing report_estado_cuenta through the statement wizard and its  
F9 rules; Web Share API, else a download) and «Por WhatsApp» (a public  
read-only link /estado-de-cuenta/<token>, signed with the database  
secret, nothing stored, expiring after distri_pedido.estado_link_dias  
days, 7 by default, only while the account is shown to the customer;  
it renders the customer's own «Mi cuenta» page). From 1024 px /cuentas  
is «Deudores y estado de cuenta»: the debtors (debtor_entries, plus the  
oldest red invoice, FIFO) with zone, seller, minimum balance and age  
filters beside the selected statement. The page loads  
static/src/cuentas/cuentas_app.*; cuentas.* stay until the next version  
(static files are served live). Bundled: the v106 cover files  
(portada2-*, og-distri-neuquen-2.jpg) are deleted; the v108 bridge to  
the backend «Asignar cliente» wizard is gone (the wizard stays); bulto  
labels print the customer's own city when it is loaded, the name  
prefix only when the city is empty; depot panel rows. No new stored  
fields, no migration.

## 19.0.1.113.0

19.0.1.113.0 (owner's tests of 18-19/11/2026): the driver app is  
static/src/reparto/app2.js (app.js stays until the next version, static  
files are served live): its state on the phone is kept per user and per  
route (IndexedDB «reparto»: another user's route is never shown and  
their pending changes are never sent as someone else; /reparto/api/sync  
refuses a batch of another user), «Tus rutas de hoy» opens a second  
route of the day without settling the first, and a route that is gone  
(/reparto/api/route?id=…) answers "reset" with the current route instead  
of a 404, keeping its pending changes. «Anular ruta» in the route form  
(administración, gerencia; models/anular_ruta.py): a test or mistaken  
route without money is undone (visits dropped, orders free, chatter on  
each order) and deleted. Planning warns (never blocks) when a driver has  
two routes of the same date and trip. A cancelled order closes its  
«Pedido para revisar (rojo)» activities. AgilPedido: an aborted live sync  
opens one incident (activities for administración and gerencia, a red  
banner on /tablero) that the next good sync closes; the state lives in  
the parameter distri_pedido.agil_incidente; a run without changes leaves  
no record. cuentas.js / cuentas.css are no longer referenced (the files  
are removed with the install). The pasted AgilPedido message  
(models/importar_pedido.py): an exact full name with a pack text sold per  
unit («… Display x 12 u.») takes its own unit; among same-name products the  
temporary AgilPedido copy wins while the switch is on; «Corregir y  
recordar» with the product and unit it already had learns nothing.  
No new stored fields, no migration.

## 19.0.1.114.0

19.0.1.114.0 (go-live 19/11/2026): /proyecto becomes «Capacitación Distri  
Neuquén», the owner-approved staff training page (role picker, steps,  
«Si pasa esto…», «Ya lo sé hacer», order cycle, «Practicá sin miedo»);  
the former project hub lives collapsed in «Historia del proyecto».  
Styles and script: static/src/proyecto/ through the kit route. The  
presentations' strip goes back to /proyecto#historia. No new stored  
fields, no migration.

## 19.0.1.115.0

19.0.1.115.0 (go-live fixes, owner-approved review): package labels  
are concurrency-safe; the driver app is static/src/reparto/app3.js  
(Argentine amounts without Intl, a reopened route opens again; app2.js  
stays for the cached page) and a visit's cash/transfer has a sanity  
bound; the caja refuses a box already counted in another session and  
drops a collection whose payment was reset or cancelled; a route is  
settled only from a cashier's caja; remitos and wholesale customers  
(«Es mayorista», lista oculta) only for who may see them; every staff  
role uploads receipts; staff orders take the customer's phone on file;  
one tap = one order; «Anular ruta» only before departure; multi-role  
users land on Inicio; «Salida de caja» ignores a twin post. No new  
stored fields, no migration.

## 19.0.1.116.0

19.0.1.116.0 (stress test on the practice copy): a pasted AgilPedido  
«May …» line whose full name is a temporary product takes it at its own  
price, and «Corregir producto» always resolves the line (also to a  
«May …» product or the same one proposed); /rutas says when the  
customer is missing; cash amounts up to $ 10.000.000.000; the route's  
remitos follow the single remito's access rule; a failed invoice at  
packing warns every person of administración/gerencia and shows on  
/tablero. No new stored fields, no migration.

## 19.0.1.117.0

19.0.1.117.0: «Cobros en efectivo cargados en Online» on /caja: a cash  
payment the cashier registered in Odoo Online (the read-only mirror,  
Online cash journals in distri_pedido.online_diarios_efectivo) enters  
his open caja once («Traer a mi caja», kind «online», unique  
distri.caja.movimiento.online_payment_id) without a lab payment nor an  
account row; «Sacar de mi caja» while open; cancelled in Online, it  
leaves the open caja. The closing books it against the «cobros de  
Online» account (suspense by default), never the receivable. New  
column and index created by the upgrade; migrations/19.0.1.117.0 sets  
distri_pedido.caja_online_desde (the list starts at the first caja).  
Also in 19.0.1.117.0 (real case S00239): /armado lists «Facturados sin  
armar» (confirmed orders invoiced by hand before packing, last 14  
days), which the normal list hides and route planning cannot take;  
«Ya lo armé» asks the bultos, marks the order packed and validates its  
depot delivery as ordered, without a second invoice  
(models/factura_sin_armar.py). No new stored fields.

## 19.0.1.119.0

19.0.1.119.0: orders of the same customer travel together on the  
routes, each with its own invoice (never merged): /rutas shows them  
side by side with the address, moving one moves the customer's other  
movable orders, and a route whose customer has another open order off  
it is warned on the board and before «Controlado» in /despacho  
(models/planificacion.py). Also: «Bajar al depósito» on /despacho is  
one tap (the reason is optional, «Bajado en el despacho»); /proyecto  
and /presentacion* need an internal user (controllers/proyecto.py  
staff_only: logged out → login, portal → 404); Inicio gets the  
«Capacitación» tile and /proyecto «Ir a practicar». No new fields, no  
migration.

## 19.0.1.120.0

19.0.1.120.0 (owner, day 1): every packer and driver lands on Inicio  
(res.users._distri_landing) with a tile for each screen he may open  
(Cuentas for whoever opens the accounts app), and every staff screen  
has «Inicio» (button next to the floating gear and first link of the  
«Ajustes» sheet, views/kit.xml dn_ajustes); a seller locked to /cuentas  
who also packs or drives lands on Inicio without backend tiles. Wholesale  
customers: administración and gerencia see them and their balance in  
/cuentas (deudores.direct_customers wholesale=True); the driver  
delivers and collects their stops like any other, «Ver cuenta» of a  
wholesale customer stays with administración. No new fields, no  
migration.

## 19.0.1.121.0

19.0.1.121.0 (owner, from real use): the colour of «Pedidos para  
revisar» is the order status (sale.order.distri_revisar_color, stored,  
from state and customer): green confirmed, yellow not confirmed, red  
not confirmed and without a real customer, grey cancelled; sorted by  
distri_revisar_orden. /revisar: tabs «Por confirmar» (default),  
«Confirmados», «Retenidos», «Todos»; the risk reasons are chips of the  
orders not confirmed yet. The risk (distri_semaforo) stays and feeds  
those chips and the gerencia alert, minus «Sin WhatsApp», which is no  
longer a risk. Inicio's «Pedidos para revisar» badge counts the orders  
missing confirmation; the banner, the ones without customer. Two new  
stored fields, computed by the upgrade from state and customer (no  
searches, no alerts); no migration.  
Also in 19.0.1.121.0 (owner, real order S00296): the package label of  
a parcel (encomienda) shows only the recipient (who picks it up, DNI,  
the parcel's town, the order's phone) and the «Remite» block (the DN  
logo in black, the sender from the new editable parameter  
distri_pedido.encomienda_remitente, the company line under it); the  
package box, the order number and the barcode stay. Other labels are  
unchanged.

## 19.0.1.122.0

19.0.1.122.0 (owner): the home page «/» no longer shows the «Farmacia ·  
Venta libre» card (controllers/sitio.py CATEGORIAS_OCULTAS_INICIO, by  
the section key); /pedido is unchanged. «Rearmar» on the sale order  
form (models/rearmar.py, administración; gerencia implies it): an  
invoiced order not delivered and without payments goes back to /armado  
as the script of 20/11/2026 did (invoice and order cancelled, a  
confirmed copy back in the packing queue, both chatters linked). An  
invoice with a CAE of ARCA is refused. «Inicio» lists its tiles in  
the order of the daily work (controllers/tablero.py  
DEFAULT_TILE_ORDER, one list a per-user order can replace later).  
The driver app gets «Rutas anteriores» (/reparto/anteriores,  
controllers/reparto_anteriores.py): his own routes of the last 30  
days, read only, with each visit's result and what he collected,  
never a customer's balance. No new fields, no migration.

## 19.0.1.123.0

19.0.1.123.0 (owner, invoice 0001/2026/08157 paid by PCSH1/2026/00469  
still red): the red of the statement is allocated by priority passes  
(models/estado_cuenta.py mark_owed): reconciliations of this Odoo, then  
the invoice a memo names (full number or 5-digit tail), then an exact  
amount nearest in date, then FIFO. The red total still equals the  
balance. Statement rows carry line_id, reconciled and memo (never  
shown). «Deudores» keeps dating «Deuda más vieja» FIFO  
(mark_owed_fifo). No new fields, no migration.

## 19.0.1.124.0

19.0.1.124.0 (owner): a cash payment the cashier registers on the  
invoice enters his open caja when it is posted (models/caja_pago.py,  
same 19.0.1.118.0 rule; the route and depot box flows opt out); with  
no open caja a note and a notice say it goes to the next one.  
«Registrar pago» proposes the caja's journal (CSH1) to a cashier, «Banco»  
stays. Confirming a Mercado Pago income already registered by hand in a  
bank journal of the same customer, amount and +-2 days ties the card to  
that payment (no second payment); two candidates stop it  
(models/cobros.py _bank_twin_payments). Forward only: no migration, past  
payments and cajas untouched.

## 19.0.1.125.0

19.0.1.125.0 (pendientes L2): /cobro lists the invoices the statement  
still marks owed, this Odoo's and the old Odoo Online ones («Online»),  
and pays an Online one on its own: an unreconciled payment whose memo  
ends with the invoice number and whose new  
account.payment.distri_history_invoice_id links it by id to the history  
row (never oldest first, never lab_payment_id, so the caja keeps it).  
mark_owed clears that row by id before any memo match (pass 1b): an  
Online number may also be a lab number (L4). Same box and journal as  
any /cobro cash. New column only: no migration, past records untouched.

## 19.0.1.126.0

19.0.1.126.0 (D11 replaced, analisis-cobro-un-paso-2026-11-21): a  
receipt is credited when validated («Acreditar», models/acreditar.py):  
payment in «Mercado Pago» at once, card «Acreditado · a verificar»  
(credited_by_id, credited_at, audit_state); the report later ties to it  
by operation, operation with one OCR slip, amount and time, or amount,  
customer and day (unique), never a second payment. «Acreditar  
comprobantes»: cajero, reparto, vendedor, administración, gerencia,  
admin; customer-sent receipts wait in «Para acreditar» for  
administración, gerencia or admin; drivers' receipts follow  
distri_pedido.acreditar_repartidor (inmediato by default). Warning over  
$ 100.000 in favor (distri_pedido.acreditar_aviso_saldo_a_favor). The  
statements show «Pago confirmado» (✓) once the report tied the payment.  
One-time notice on /tablero (res.users.distri_aviso_acreditar_visto).  
New columns are prefetch=False and guarded (models/esquema_v126.py) so  
a restart before -u keeps v125 behaviour. No migration: past payments,  
cards and balances untouched.

## 19.0.1.126.1

19.0.1.126.1 (practice of v126: receipts uploaded without customer or  
left uncredited): on the staff upload (/comprobantes and «Compartir con  
Distri», same form) the customer is mandatory; «No está en el sistema»  
+ who sent it (distri_whatsapp_message.distri_sender_note) leaves it  
«Pendiente de asignación», no customer created, assigned and credited  
by administración, gerencia or admin. «Subir y acreditar» uploads and  
credits in one step with _distri_credit (same defenses; a warning is  
confirmed with «Acreditar igual» without uploading again). Customers are  
only SUGGESTED from the reading (payer CUIT, order/invoice number, payer  
name; /comprobantes/sugerir before the upload), never set by  
themselves on a staff upload. The uploader cancels (soft, image kept,  
credit undone), replaces or turns his upload the same day while not  
verified by MP; administración, gerencia and admin always. A cancelled  
file can be uploaded again. Large photo with zoom on the upload screen.  
models/subir_v126_1.py. New column prefetch=False and guarded  
(v126_1_ready). No migration.

## 19.0.1.126.2

19.0.1.126.2 (practice of v126.1: a cashier re-uploading his own photo  
«No está en el sistema» was refused, and after cancelling it the attempt  
still said «ya estaba»): a cancelled upload is never a duplicate on any  
path of _distri_upload_duplicate; one still holding its unique  
wa_message_id frees it (CANCEL_KEY) on cancel and lazily on the next  
duplicate check. The same bytes as one's own uncredited receipt pending  
assignment offer «Ya subiste este comprobante y quedó sin acreditar.  
Completalo:» (/comprobantes/<id>/completar: photo, amount, suggestions,  
customer picker, «Completar y acreditar» through _distri_credit with  
every defense and warning; no new record). Someone else's or a credited  
receipt is still refused, naming who uploaded it and its state.  
models/subir_v126_2.py. No new column, no migration.

## 19.0.1.126.3

19.0.1.126.3 (owner, SALAZAR YANET LORENA: invoice 0001/2026/05777 paid  
the same day by PCSH1/2026/01889 + PBNK1/2026/03670 still red): the red  
rule gets pass 3b «pago dividido» after the same amount and before FIFO  
(models/estado_cuenta.py _split_payments): 2 or 3 open credits whose  
remaining amounts add up exactly (to the cent) to an open invoice, all  
dated from its day to 7 days after, pay it. Invoices by date; smallest  
maximum gap, then fewer credits, then the earliest; a full tie is  
skipped (never guessed). At most the 12 nearest credits per invoice.  
The red total still equals the balance. No new fields, no migration.

## 19.0.1.127.0

19.0.1.127.0 (owner, small improvements; models/paquete_v127.py):  
/armado «Buscar cliente o pedido» filters the cards on the phone by  
customer or order and hides empty zones, outside #lista so the 60 s  
refresh keeps the query. The packer: «Armó: Juan» under the package box  
of the common label, packed_by/packed_at/missing (also fully missing  
lines) on the driver's stop with a compact card in app3.js, and the  
«Armado» tab banner with /armado's sentence (sale.order  
distri_armado_resumen, computed, not stored). Receipt photos zoom (form  
and WhatsApp message) with «Foto en pestaña nueva»; the receipt list no  
longer edits the amount (open_form_view). Home subtitle and meta  
description without brands nor «farmacia». Tile «Reparto» is  
«Rendiciones y casos» on «Rendición de caja» (the Reparto menu bar stays);  
menu «Planificación (PC)» removed (/rutas gets «Rendiciones»).  
Self-dispatch: administración and gerencia may control their own  
route's load (models/despacho.py can_self_dispatch), noted once on the  
route «Autodespacho: X controló su propia carga»; a plain driver never.  
Customer suggestion by «0001/2026/NNNNN» and a bare 5-digit tail (the  
v123 memo parser) in lab invoices and Online history; a tail only when  
it names one customer. No new stored column, no migration.

## 19.0.1.127.1

19.0.1.127.1 (owner): the tile «Rendiciones y casos» opens the kit page  
/rendiciones (controllers/rendiciones.py, views/rendiciones_app.xml,  
/deposito's look) instead of the backend «Rendición de caja»: «Recibir  
rendiciones» (/caja/rendicion), «Rutas para rendir» (/rendiciones/rutas,  
each route opens its backend form), «Casos», «Cargos al repartidor»,  
«Comprobantes pendientes» (backend menus) with count badges, and  
«Ajustes de reparto (PC)». Same access as the tile (the menu); the tile  
still hangs from that menu, so «Reparto» stays out of the app list.  
Until the module is updated /rendiciones sends to the backend menu.

## 19.0.1.128.0

19.0.1.128.0 (docs cobros/analisis-cobro-un-paso-2026-11-21.md, audit  
2026-11-22 «En v128»): «Cobrar» in one step from the customer invoice  
(wizard distri.cobrar.wizard, models/cobrar_wizard.py) and /cobro: cash  
plus one or more transfers, «A cuenta» / «Factura del sistema» /  
«Factura de Online», engine distri.cobro.collect (models/cobrar.py). A  
cashier's cash goes to CSH1 and his open caja at once (v124 hook); each  
transfer needs its receipt and is credited by the v126 machinery  
(_distri_credit). A cashier loses «Pagar» and the «Banco» journals  
(Gerencia/Sistemas keep them; Administración too unless also Cajero,  
parameter distri_pedido.cajero_admin_conserva_banco). Interactive OCR  
gives up after distri_pedido.ocr_segundos (default 7). /cobro only for  
cajero, reparto, vendedor, administración, gerencia and Sistemas. The  
payment opens its receipt card and its collection, the card the  
collection's payments. The v126 rollout guards (models/esquema_v126.py)  
are gone. New tables only (distri.cobro and its links): no migration.

## 19.0.1.129.0

19.0.1.129.0 (docs cobros/analisis-cobro-un-paso-2026-11-21.md «Objetivo  
2», decisions 5-7; audit 2026-11-22 «En v129»): every Mercado Pago report  
upload runs the full collections audit (models/auditoria.py): every  
credited receipt and every electronic payment up to the last movement of  
the reports, the match cascade, audit_state complete, «sin comprobante»,  
duplicates, anomalies in «Auditoría de cobros» («Marcar revisado»,  
«Anular pago»), the 3-day alert to Gerencia (by report coverage) and the  
daily summary per person (cron). A report income that may be a credited  
receipt of the same customer and amount (±$1, ±2 days) is never  
confirmed with a second payment. Unique partial index on the operation  
of credited cards plus the missing indexes of distri_mp_collection. The  
bank-twin guard proposes the tie, a person confirms it. «Pago a  
proveedor de Distri» (models/pago_proveedor.py): group  
grupo_pago_proveedor, journal PPCC, list «Autorizados por Gerencia».  
SFTP fetcher of the report (models/mp_sftp.py), cron disabled.  
migrations/19.0.1.129.0 grants the new group to Denis and the admins.

## 19.0.1.129.1

19.0.1.129.1 (owner's UX fixes to the v128 «Cobrar»): the wizard opens  
with one empty transfer row and a clear «+ Agregar transferencia» button;  
an empty row (no file, no amount) is ignored on collect; «Total  
transferencias» shows only when a transfer has an amount. Each transfer  
opens a form with its receipt big (image, or PDF in the PDF.js viewer;  
widget distri_receipt_preview, static/src/js/receipt_preview.js). /cobro  
previews the picked receipt big (<img>, or <iframe> for a PDF) with a tap  
to full screen. Views and assets only: no migration.

## 19.0.1.129.2

19.0.1.129.2 (owner's design of 22/11/2026, models/efectivo_a_rendir.py):  
the cash a driver marks at a visit becomes the customer payment at once,  
applied oldest invoice first, in the driver's own «Efectivo a rendir ·  
<driver>» cash journal (created the first time, like «Caja depósito»),  
linked to the stop and the route and marked «a rendir» (statement:  
«Efectivo cobrado por el repartidor, a rendir»). An edit of the visit  
(other amount, «No pagó», not delivered) cancels and remakes it; a resend  
changes nothing; one live payment per stop (unique partial index). The  
settlement reuses it (no second payment), adds it to the route's  
payments and verifies it (✓ «Pago confirmado»); the caja counts the route  
and its closing reconciles those payments as before, a shortfall stays  
the driver's cash case. The audit flags an «a rendir» payment older than  
distri_pedido.auditoria_dias_efectivo_a_rendir days (default 1) and  
alerts Gerencia; never «sin comprobante», never matched against Mercado  
Pago, never «Anular pago». migrations/19.0.1.129.2 leaves the routes on  
the road or closed at the upgrade on the old path (payments at  
settlement, `distri_cash_at_settlement`).

## 19.0.1.129.3

19.0.1.129.3 (owner): the WhatsApp text the customer sends after ordering  
follows AgilPedido's format (controllers/main.py _mensaje_whatsapp):  
«Soy *NOMBRE* y quiero hacer el siguiente pedido hacia *DOMICILIO*:»  
(or «para retirar en el depósito», «por encomienda a la terminal de»),  
«- N x Producto ($ 13.760,00)» with AgilPedido's money format (thousands  
dot from 10.000 up), «*Total: $ ...*», «Comentario:», then the compact  
extras and, at the end, the code line and ONE link: «Tu pedido (link  
personal, no lo compartas): <base>/p/<token>». /p/ now sends the team to  
the backend order and everyone else to «Tu pedido» (/pedido/<access  
token>); «Enviar al cliente» and the thank-you page use /p/ too. The  
AgilPedido auto-import skips the page's own text (its code line or /p/  
link, models/agilpedido_wa.py es_mensaje_de_la_pagina). No migration.

## 19.0.1.129.4

19.0.1.129.4 (owner): no user-visible «Odoo»; the system is  
«DistriNeuquén» (base Odoo is Community, LGPL). views/marca.xml: tab  
title and favicon of web.layout, no «Powered by Odoo» (brand promotion,  
core login card, portal sidebar, notification emails, password email,  
digest), PDF report title, offline page. static/src/js/marca.js(.xml):  
backend tab title, user menu without Help/Shortcuts/«My Odoo.com  
Account», error dialog titles, session expired, toasts, «Install Odoo».  
models/marca.py + data/marca.xml (every update): core email templates  
cleaned in every language, system partner «DistriNeuquén», mail_bot  
silent (no onboarding chat). controllers/marca.py: /web/database/*  
answers 404 while list_db is off. The module's own texts: «Odoo  
Online» is «el sistema anterior», this Odoo is «el sistema»;  
migrations/19.0.1.129.4 renames them in the noupdate project records.  
New dependencies (already installed): mail_bot, digest.

## 19.0.1.129.5

19.0.1.129.5 (owner, after testing 19.0.1.129.3): a cleaner order  
WhatsApp text (models/enviar_empresa.py _distri_company_message): field  
lines «*Cliente:*», «*Dirección:*» (or «*Retira:* En el depósito», or  
«*Encomienda:* terminal de X» + «*Retira:* nombre, DNI n»),  
«*Teléfono:*»; one blank line between blocks; money without cents and  
always with the thousands dot («$ 4.240»); «*Comentario:*»; at the end  
the code line, «Tu pedido (link personal, no lo compartas):» and the  
/p/ link on its own line. AgilPedido's money format (_plata_agil) is  
gone. Every order reaches the company's WhatsApp (a plain phone, the  
server cannot send to it): «Enviar a la empresa» on the seller's  
confirmation (a pending step until tapped), on the backend order form,  
and the customer's «Enviar por WhatsApp»; any of them sets  
sale.order.distri_enviado_empresa + _el (POST /pedido/<token>/  
enviado-empresa from the page). Confirmed orders not sent show a  
warning; «Pedidos para revisar» gets the «No enviado a la empresa»  
filter and column. migrations/19.0.1.129.5 marks the earlier orders as  
sent (the step did not exist).

## 19.0.1.129.6

19.0.1.129.6 (owner): «Enviar al cliente» sends the same text as the  
company's WhatsApp (fields, lines, total, code and the /p/ link), so the  
customer checks his order line by line as with AgilPedido; the link label  
names the account only when the customer sees it. Both texts open with  
«*Pedido:* S0xxxx» above «*Cliente:*».

## 19.0.1.129.7

19.0.1.129.7 (owner): «Transferencias cargadas» under «Auditoría de  
cobros» (now a menu with «Anomalías» and this list), for Administración,  
Gerencia and Sistemas: every transfer receipt the staff credited  
(credited_at, also annulled ones) or uploaded and not credited yet,  
newest first, with who, customer, amount, operation, destination  
invoice or «a cuenta», payment, audit_state, «sin comprobante», the  
report income it crossed with, ✓ «Pago confirmado» and the photo  
(models/transferencias_cargadas.py, a read-only SQL model). Report  
incomes and customer receipts nobody credited stay out. Filters by user,  
day, week, month, range, customer, audit state, «no cruzadas» and «con  
anomalía»; groups with totals. «Resumen diario por persona» lines open  
it filtered by that person and day («Ver transferencias»).

## 19.0.1.129.8

19.0.1.129.8 (owner): «Transferencias» inside /cuentas, so Gerencia  
reviews the loaded transfers from the phone: a «Transferencias» button  
in the header (only Administración, Gerencia and Sistemas; the API  
/cuentas/api/transfers checks the same groups and answers 403 to anyone  
else), newest first, 50 per page with «Ver más»; period Hoy / Ayer /  
Semana / Mes / Fechas, person and the chips Todas / No cruzadas / Con  
anomalía / Sin comprobante, with the count, the amount and «Por  
persona» of the filter. A row opens its receipt big (image or PDF), its  
details and the customer's statement. Read-only, over the  
distri.loaded.transfer model of 19.0.1.129.7 (models/  
cuentas_transferencias.py). No migration.

## 19.0.1.129.9

19.0.1.129.9 «Imputación revisada»: reviewed allocations of the red  
rows (models/imputacion_revisada.py, distri.owed.allocation: customer,  
credit and debit line_key, amount, confidence, reason, source,  
approved_by, active). mark_owed applies the customer's active ones  
first (pass 0, by the rows' stable line_key, each up to what both rows  
still have); unknown keys or a wrong side are skipped and counted; the  
other passes run unchanged on what is left, so the red total still  
equals the balance. Staff see «Revisado: <reason>» in the row's review  
note; the customer views never read it. Sellers read (their portfolio);  
administración, gerencia and Sistemas write. Loaded with  
scripts/rojo/cargar-imputaciones.sh (dry-run unless DO_COMMIT=1). New  
model only: no migration.  
Also (owner): the home «Condiciones de compra» block says «Reparto de  
lunes a viernes, 9 a 19 hs · Feriados: consultar» and the footer adds  
«Feriados: consultar» under the delivery line (views/sitio.xml).  
Also (owner): /pedido follows the AgilPedido order exactly: products with  
no section there (e.g. «Cerveza Corona 710 x 12 u.») show FIRST, always  
open and with no heading, not last under «Otros» (agil_tienda.  
SIN_SECCION_ORDEN = -1, the sync updates it; then section posicion and  
the feed order inside each section, as before).  
migrations/19.0.1.129.9 moves the stored 9999 rows to -1.

## 19.0.1.129.10

19.0.1.129.10 (owner, 23/11/2026): the AgilPedido section «Vent espec  
Distribuidoras + $ 10.000.000» stays in AgilPedido only and no longer  
shows on /pedido (agil_tienda.SECCIONES_SOLO_AGIL, by name prefix); the  
hidden DISTRIBUIDORAS list for authorized buyers is untouched; whoever sees the  
hidden list (Gerencia, Administración, flagged customers) still sees it. Home:  
«Envíos al interior · a toda la provincia del Neuquén».

## 19.0.1.129.11

19.0.1.129.11 (owner): the incomes of the Mercado Pago report and the  
«Tablero de migración» only for the new group «Cobros: confirmar  
ingresos del reporte y migración» (grupo_ingresos_reporte, only the  
user admin, noupdate; implied by no group). Receipts are credited when  
they arrive and the report is a later audit: confirming an income  
before its receipt collides with it. models/ingresos_reporte.py gates  
every path that turns an income into a payment (`_confirm_todo`,  
`_confirm_one` and each button: Confirmar, Confirmar todos/los  
elegidos, Asignar y confirmar, Aprobar / Aprobar sin comprobante,  
Confirmar: es otro pago / no es ese pago, Confirmar of the review,  
Venta sin registrar of a pending income) and every migration approval  
with AccessError; superuser mode (crons, report import, auto ties)  
passes. The board hides the pending incomes from the rest  
(`board_visible` in the action's domain and the counters), except the  
ones waiting for a tie, which create no payment and stay with  
grupo_cobros. The migration menu is for the group only. No migration.

## 19.0.1.129.12

19.0.1.129.12 (owner): the new brand logo (navy rounded square, white  
«DN», teal smile). static/src/img/marca, built from the owner's PNGs:  
the square icon (512/192, 180 full bleed for apple-touch), favicons  
(32/16), the Open Graph image (1200x630, horizontal logo on white) and  
the horizontal logo (820 px). /pedido: the round avatar is the icon,  
og:* tags («Distri Neuquén · Hacé tu pedido») and twitter:card; home:  
og:image is the logo, the header mark is the icon; both pages get the  
favicons and apple-touch-icon (views/marca.xml marca_iconos, models/  
marca.py marca_publica, og:image absolute on web.base.url). The other  
public pages that showed the company logo as a round avatar or tab  
icon (tracking, account, password, thanks, delivery data, order link,  
signup, presentations, privacy, armado) use the icon too.  
migrations/19.0.1.129.12: the horizontal logo as res.company.logo  
(report headers) and the icon as the website favicon (/favicon.ico).

## 19.0.1.129.13

19.0.1.129.13 (owner): v129.11 left every report income to Sistemas,  
also the ones whose receipt was uploaded after the report («Subir y  
acreditar» ties it to the income and credits nothing): 74 of 112  
confirmations since 19/11. An income with its customer's receipt tied  
(`_distri_receipt_tied`: receipt «Con ingreso» with this very income,  
same customer) is confirmed again by grupo_cobros and Settings  
(`can_authorize_money`): Confirmar (card, form, list, chosen ones),  
Asignar y confirmar (with the receipt's customer), Aprobar of the  
statement, Confirmar of the review per customer and the notice of  
Confirmar. Without a receipt, Confirmar todos, Aprobar sin  
comprobante, Confirmar: es otro pago / no es ese pago, Venta sin  
registrar of a pending income and the migration board stay with  
grupo_ingresos_reporte, and so does a call with their context. The  
board shows those incomes to everybody; `can_confirm_income` is per  
card and hides the buttons (`invisible`, the server check is the  
guard); `can_confirm_income_any` keeps Venta sin registrar for the  
group. «Subir y acreditar» of a receipt whose transfer is already in  
the report confirms that income at once when the match is sure (same  
operation, or same amount and customer within 2 minutes of the time  
read), with every guard of a confirmation and the credit's own  
(customer, amount, a receipt older than yesterday for approvers); the  
receipt's card ends credited, tied to the income, «verificado», with  
the income's payment: one payment. No migration.

## 19.0.1.129.14

19.0.1.129.14 (owner): «Es un pago a proveedor autorizado por  
Gerencia» in «Subir comprobante», only for grupo_pago_proveedor (the  
page shows it, the server checks it: AccessError otherwise). The  
option on /comprobantes takes one file, the customer, the supplier (an  
existing partner by name or CUIT, /comprobantes/proveedores, or a new  
one from the CUIT and name read on the receipt; the destination CUIT  
of the reading preselects an existing supplier), the amount and the  
transfer date (prefilled from the reading, editable) and «Autorizó» (a  
Gerencia or Sistemas user, the current user when he is Gerencia). It  
uploads the receipt and registers it in one savepoint: a  
`distri.supplier.payment` with the file, posted (the customer is  
credited in PPCC). The receipt ends «Ya registrado», note «Registrado  
como pago a proveedor PPC-…», linked (`distri_supplier_payment_id`),  
bucket «Aprobado», label «Pago a proveedor»; its «Esperando reporte MP»  
card is discarded with the new reason «Pago a proveedor autorizado por  
Gerencia»: never offered for crediting again nor matched against the  
report. A receipt refused for «transferencia a otra cuenta» links  
«¿Es un pago a proveedor autorizado? Cargalo como pago a proveedor»  
(the upload result, its row, «Ver comprobante») to  
/comprobantes/<id>/pago-proveedor, the same form for the receipt  
already uploaded. Guards: the same receipt (operation or file  
checksum) once, as a supplier payment or as a credit (the credit  
review refuses a receipt that is already a supplier payment); amount  
> 0; never the generic customer. Backend: «Autorizados por Gerencia»  
shows the receipt («Comprobante», the uploaded receipt and its  
operation). models/pago_proveedor_subir.py. migrations/19.0.1.129.14:  
the checksum of the receipts of supplier payments loaded by hand.

## 19.0.1.129.15

19.0.1.129.15 (owner, 23/11/2026): /pedido search box closes the phone  
keyboard on Enter (blur, no submit), like AgilPedido; type="search" and  
enterkeyhint="search" show the search key. The «Ajustes» gear of /pedido  
is a small wrench that no longer pushes the logo off center, and the  
line «Precios de la lista mayorista general» is gone. Compact header: a  
64 px logo, no locality line, the data in one wrapped row; the search  
no longer prints «N productos» (only «Nada coincide»).

## 19.0.1.129.16

19.0.1.129.16 (owner-approved items of the board proposal and the  
pending list):  
A. Board with less noise: `_cron_alerts` no longer creates «Cobro sin  
   resolver en el tablero» for the incomes of the report (it stays for  
   «Sin transferencia» and the authorized deliveries waiting for the  
   report); migrations/19.0.1.129.16 deletes the open ones of that To-Do  
   on the income cards (no chatter). «Cierre diario» and «Sin  
   identificar» (menu and board counter) only for grupo_ingresos_reporte;  
   the data stays.  
B. The driver sees «Pagado / comprobante cargado» in the visit  
   (models/reparto_pagos.py): `payments` per stop in the route and in  
   the /reparto/api/load poll (credited or waiting, amount, when, who,  
   channel, verified with MP), the order's receipts first, else the  
   customer's since the stop exists; none for a wholesale customer.  
   /reparto/api/receipt serves the receipt only for the driver's own  
   stops. static/src/reparto/app4.js, loaded after app3.js (which gets  
   two guarded hooks and works alone for the cached page), draws the  
   green or amber notice, «Ver comprobante» fullscreen, and polls while  
   a visit is open. Only informs: no balance changes, nothing credited.  
C. Home (pendiente 55): the «Cigarrillos» card no longer names Red  
   Point, Master and Kiel, and «Quiénes somos» no longer says farmacia.  
D. Armado (pendiente 63): the «Buscar cliente o pedido» box (customer  
   name and order number, on the loaded list) shows the search key and  
   closes the phone keyboard on Enter, like /pedido.

## 19.0.1.129.17

19.0.1.129.17 (pendiente 86, what 19.0.1.129.4 left showing «Odoo»;  
the module's «Odoo Online» texts, the previous system, stay): no  
<meta name="generator" content="Odoo"> on the website pages; the tab  
icon of the backend, login and staff pages and the icons of the  
home-screen apps (/tablero, /pedido, /cuentas manifests; distri_tema

## 19.0.1.1.1

19.0.1.1.1 for /web/manifest) are the brand icon (models/marca.py  
marca_manifest_icons; no maskable variant); portal  
quote/purchase without «Connect with your software!» and its dialog  
about Odoo; every translated text of the web client and the website  
says «DistriNeuquén» (static/src/js/marca_textos.js patches  
TranslatedString.valueOf, in both bundles). No migration.

## 19.0.1.129.18

19.0.1.129.18 (pendiente 78): «Mis ventas» (/mis-ventas, kit page,  
read only; models/mis_ventas.py, controllers/mis_ventas.py,  
views/mis_ventas_app.xml, static/src/mis_ventas/): the orders whose  
salesperson is the user, Gerencia everyone's with a seller picker  
(decided on the server). Search by customer or number (live in the  
page, ?q= on the server; Enter closes the keyboard), period (hoy, esta  
semana, este mes) and status filters; each card: number, customer,  
date, amount, status, armado and its shortages, delivery  
(distri_delivery_state) and payment (its posted invoices); totals at  
the top (orders, amount, cobrado / a cobrar). Tile «Mis ventas» in  
Inicio and a link in «Ajustes» (a seller locked to /cuentas). No  
migration.

## 19.0.1.129.27

19.0.1.129.27 (owner, 24/11/2026; behind distri_pedido.caja_v2, OFF by  
default: with it off the caja behaves as 129.26): A. a person's cash  
shortfall (rejected expense, a settlement's «a cargo» / «lo trae  
mañana», the cashier's count) is that employee's debt in «Deudores  
varios» (1.1.5.01.010) under his res.users partner, and the «ajuste»  
cancels it; surpluses and the opening float stay in «Diferencias de  
caja». B. #103 «Adelanto para la ruta» in /caja: cash for a route that  
comes back in its settlement. models/caja_v2.py has the mapping table.  
Scripts: scripts/correcciones/v129_27_activar_caja_v2.sh and  
v129_27_deudas_iniciales.sh (dry run). No migration.

## 19.0.1.129.28

19.0.1.129.28 («Reparto v2», the owner-approved «cobro del repartidor»  
proposal, stages 1 and 2; behind distri_pedido.reparto_v2, OFF by  
default: with it off the driver app and the server behave as 129.27).  
models/reparto_v2.py and static/src/reparto/app5.js (loaded after  
app4.js; app3.js gets guarded hooks): the one-screen visit with what is  
due precomputed, the receipt code optional, «Ya estaba pagado» with debt  
accepted «a revisar», a partial payment charged to the driver with a  
To-Do for the salesperson (decision C, PENDING OWNER CONFIRMATION:  
current-account customers, distri_cuenta_corriente, and the hidden-list  
ones are exempt; parameter distri_pedido.reparto_v2_exento_cc), a late  
receipt closes the driver's charge by itself, «Mis comprobantes a  
reclamar» on the app's home (GET /reparto/api/home), a gentle reminder  
of a route of an earlier day left open, and #4 the driver's own visit  
order (POST /reparto/api/order). New column res.partner  
distri_cuenta_corriente. Script scripts/correcciones/  
v129_28_activar_reparto_v2.sh. No migration.

## 19.0.1.129.29

19.0.1.129.29 («Etapa 3a · Navegación y kit mínimo»). #100, live for  
everyone: «‹ Atrás» goes UP one level in the three hash apps that  
pushed history (despacho.js, cuentas_app.js, reparto/app3.js and the  
app5.js screens drawn by it); the parent of every staff screen is  
declared once in controllers/kit.py SCREEN_PARENTS. Behind  
distri_pedido.ui_v2 (OFF by default): the role's bottom bar  
(kit.role_nav) on every top-level kit screen, and /pedido and /cobro  
with the kit's look (static/src/kit/pedido_v2.css, cobro_v2.css), same  
markup, fields, steps and posts. Script scripts/correcciones/  
v129_29_activar_ui_v2.sh. No migration.

## 19.0.1.129.30

19.0.1.129.30 («Nueva venta», stage 1 of the owner-approved proposal;  
behind distri_pedido.nueva_venta, OFF by default: with it off nothing  
changes). One kit screen /nueva-venta (controllers/nueva_venta.py,  
models/nueva_venta.py, views/nueva_venta_app.xml, static/src/  
nueva_venta/) and its Inicio tile: the customer, the cart priced with  
his list, «Pegar mensaje de AgilPedido» (today's parser) and four  
exits that reuse today's paths: «A armar» (/pedido's order, confirmed),  
«Presupuesto» (/pedido's order), «Mostrador» and «Ya entregado»  
(administración and gerencia; a backend quotation, the counter sale /  
packing as ordered, «Ya entregado» flagged distri_entregado_fuera with  
the day and reason, remito dated that day). New columns sale.order  
distri_entregado_fuera_fecha, distri_entregado_fuera_motivo. Script  
scripts/correcciones/v129_30_activar_nueva_venta.sh. No migration.

## 19.0.1.129.31

19.0.1.129.31 («Tablero de verificación», first slice, plan Etapa 5;  
behind distri_pedido.verificacion_v2, OFF by default: with it off  
nothing changes). models/verificacion.py: the customer's receipt  
credits itself only on a sure match with the report already loaded  
(exact operation, or same amount within 2 minutes; never a round  
amount, never a WhatsApp chat import) and a person always checks it  
(«Revisado»); a round amount tied by time waits in the staff's  
one-step crediting; a receipt without operation number equal to  
another one is held as «Posible duplicado» instead of closed; the  
«histórico» mark (script, dry run by default) hidden by the board's  
default filter. The queues on the kit (controllers/verificacion.py,  
views/verificacion.xml, /verificacion) with owner, term and an Inicio  
count. New columns distri.mp.collection auto_credited, human_check,  
human_checked_by_id, human_checked_at, historic; distri.whatsapp.  
message distri_twin_review, distri_twin_of_id, distri_twin_ok.  
Scripts scripts/correcciones/v129_31_activar_verificacion.sh and  
v129_31_marcar_historicos.sh. No migration.

## 19.0.1.129.33

19.0.1.129.33 («Etapa 3b», part 1; every change behind an existing  
flag, with all flags off the module behaves as 129.32). ui_v2:  
/despacho and /cuentas on the kit's look with the role's bottom bar  
(kit.legacy_ui, static/src/kit/despacho_v2.css, cuentas_v2.css; same  
JS, data, buttons and permissions); «Equipo» (#74, /equipo, read-only,  
administración, gerencia and Sistemas) and «Ordenar el Inicio» (#3,  
/tablero/ordenar, each user's own order of the tiles), in  
controllers/equipo.py and views/equipo.xml. reparto_v2: in the driver  
app (app5.js) a tap the visit screen cannot take says why (route  
closed: «Reabrir la ruta»; held, parcel, red, «Llegué» first) instead  
of doing nothing, and the customer's WhatsApp is editable on  
«Ubicación y horarios» (the same «whatsapp» sync event as the old  
visit). New column res.users distri_inicio_orden. No migration.

## 19.0.1.129.34

19.0.1.129.34 («Etapa 3b», part 2; behind distri_pedido.ui_v2, with it  
off the module behaves as 129.33). The order, the invoice and the  
customer as read-only kit screens (/pedidos/<id>, /facturas/<id>,  
/clientes/<id>; controllers/fichas.py, views/fichas.xml, static/src/  
kit/fichas.css) for vendedor, administración, gerencia and Sistemas,  
with exactly the backend's record visibility (check_access, plus the  
external seller's customer check), links to the kit screens that act  
on them and «Ver en Odoo» for administración and Sistemas. The kit  
links that opened the Odoo form (/revisar, /deposito/mostrador,  
/agilpedido, «Asignar cliente») open those screens instead, and  
«Mis ventas» links each order (#99). The Odoo menus only Sistemas  
uses leave everybody else's menu bar (models/menus_sistemas.py,  
ir.ui.menu._load_menus_blacklist; no menu, group or access right is  
written). One green in the kit files (dn.css --dn-primary, value  
unchanged). No new column, no migration.

## 19.0.1.129.35

19.0.1.129.35 (plan unificado, Etapa 4: the rest of «Nueva venta» and  
«Anular venta»; behind distri_pedido.nueva_venta, and ui_v2 for the  
order screen's actions; with them off the module behaves as 129.34).  
«Anular venta» in one step on /pedidos/<id>/anular for administración  
(models/anular_venta.py, controllers/anular_venta.py): what will  
happen, the reason, then Odoo's standard reversal (a credit note  
posted and reconciled with each invoice; no posted move edited or  
deleted, nothing unreconciled), the standard return of each remito and  
sale's own cancel; refused with money reconciled or a route not  
settled. «Aprobar» a quotation on /pedidos/<id> for whoever may confirm  
it in the backend, with the backend wizard's WhatsApp question. In  
«Nueva venta»: the WhatsApp question instead of the refusal, «Va por  
encomienda», «Repetir» a previous order, the customer's account, the  
draft on the phone (#59), «Nombre y apellido» and the shop's GPS (#56);  
its tile replaces «Tomar un pedido» and, in /deposito, «Venta en  
mostrador». «Ya lo armé» and «Rearmar» become corrections with a  
reason, and «Ya lo armé» / «… y ya se entregó» are two forms apart,  
each confirmed by name. New columns: sale.order distri_contacto_nombre,  
distri_anulada_motivo, distri_anulada_por_id, distri_anulada_el. No  
migration.

## 19.0.1.129.36

19.0.1.129.36 (owner's decision B, 25/11/2026; behind  
distri_pedido.nueva_venta, off = 129.35): «Facturar igual» is gone  
(models/factura_sin_armar.py): the wizard no longer offers it and the  
server refuses an order not packed yet, pointing to «Nueva venta». A  
customer invoice not linked to a sale order («factura directa») is  
posted only by the new group «Facturación directa de servicios» and  
only with services or lines without a product (models/  
factura_directa.py, account.move._post); sale invoices, reversals,  
vendor bills and the AJC/VSR tools are not affected. The group is  
filled by scripts/correcciones/v129_36_facturacion_directa.sh (Denis,  
Gonzalo, Ale, by login). «Vuelve al stock» no longer shows «..». No  
new column, no migration.

## 19.0.1.129.37

19.0.1.129.37 (owner, 25/11/2026): receipts of the counter sale and  
the depot hand-over (behind distri_pedido.nueva_venta, off = 129.36;  
models/comprobantes_mostrador.py): a transfer asks «Subir comprobante»  
(one or several files on the spot, through the staff upload's  
pipeline, naming the order) or «Lo manda después» (the pending receipt  
at the name of whoever delivered, expiring and charged with the  
driver's rules, closed by the same rules; «Mis comprobantes a  
reclamar» in /deposito/reclamar and a row in Inicio). «Subir  
comprobante» (/comprobantes) behind distri_pedido.verificacion_v2: a  
drop zone for the PC and several files sent one per request, each a  
receipt of the chosen customer, never credited on upload, with a  
result per file; links from the verification board and the customer  
screen. New column distri.promised.transfer.distri_user_charge; new  
receipt channel «deposito». No migration.

## 19.0.1.129.38

19.0.1.129.38 (plan unificado Etapa 5, second slice of the  
verification board, behind distri_pedido.verificacion_v2 unless said;  
models/verificacion_tramo2.py): decision 2 of 24/11 (a delivery «Ya  
estaba pagado · a confirmar» goes after 48 h to queue 9 «Entregados a  
confirmar» and a To-Do for Ale and Denis); queue 7 «Reclamar por  
WhatsApp» (a note on the card, then wa.me) and the flag/filter  
«Comprobante de otro cliente»; the filter «Sin cliente» (#48);  
«Comprobantes subidos» by who sent them and state (#10, #66,  
/verificacion/subidos); the round-amount rule also for the report's  
ties of credited receipts (`_match_credited` and the audit). NOT behind  
a flag, a bug fix of the proposed figure: «Ajustar saldo» computes the  
difference against the account statement (`_distri_account_balance`)  
instead of the review's lab balance, which missed the sales invoiced in  
the lab; the review figure is shown when it differs (new column  
distri.balance.adjustment.review_balance_before). Script  
scripts/correcciones/v129_38_cerrar_alertas.sh closes the old «Cobro  
sin resolver» alerts (activities only). No migration.

## 19.0.1.129.39

19.0.1.129.39 (review of 129.33-129.38): the kit's order and invoice  
screens, «Aprobar» and «Anular venta» also apply the external-seller  
rule (res.users._distri_may_reach_record: the standard «Personal  
Orders/Invoices» rules let any seller read the ones without  
salesperson); every depot transfer item carries the user-charge mark  
with nueva_venta on, whatever the receipt answer; activating  
nueva_venta is refused while «Facturación directa de servicios» has  
nobody; the 48 h To-Do of a delivery «a confirmar» goes by login  
(distri_pedido.a_confirmar_logins, default admin,denis); Odoo's  
reversal of a posted credit note is not a «factura directa»; queue 7's  
«otro cliente» in two searches for all rows; behind verificacion_v2,  
proposed ties of credited receipts in queue 5 with «Cruzar» (the  
standard tie, models/verificacion_cruces.py). No migration.

## 19.0.1.129.40

19.0.1.129.40 («Nueva venta más rápida», owner 25/11; behind  
nueva_venta): a customer on file needs no phone or address (main.py  
_datos_faltantes `ficha`), the WhatsApp is asked only at an exit that  
confirms while it is required; «Datos del cliente» and «Nuevo cliente»  
sheets (written as the user); «Elegir productos» = /pedido's catalog  
page on the whole screen with the customer's list  
(/nueva-venta/productos), back to the draft at the exit step; a found  
product goes to the cart with the cursor in its quantity; the same  
product posted twice is one line. Without a switch (client side only):  
the phone keyboard closes after Enter or a choice on every page with  
the gear (static/src/kit/teclado.js, touch screens only) and /pedido's  
cart is kept on the device for 3 days (static/src/js/pedido_borrador.js).  
Texts: the stock legend says the link lets the customer add products  
until the packing (STOCK_NOTICE_SHORT unchanged), and the company  
WhatsApp text names the order once (no «*Pedido:*» line when the code  
line is there). No migration.

## 19.0.1.129.41

19.0.1.129.41 («Contactos», behind ui_v2): /contactos lists and  
searches the contacts (one page per query, record rules as in the  
backend, balances of the page in one batch: res.partner.  
_distri_account_balances); /clientes/<id>/editar edits what the user  
may (administración/gerencia every field the team uses, as the user; a  
seller WhatsApp, address and town, as 19.0.1.129.40's «Datos del  
cliente»); «Nuevo contacto» is 19.0.1.129.40's «Nuevo cliente»;  
«Confirmar» / «Unir con…» for customers «a confirmar» (merge only  
without any accounting on it). Kit links to the Odoo contact form open  
the kit screen. No migration.

## 19.0.1.129.43

19.0.1.129.43 («Cuentas de clientes» on the DistriNeuquén design  
system, behind ui_v2): /cuentas is ONE list of every customer, highest  
debt first, then zero and credit balances, read by pages from  
/cuentas/api/list (batched balances, server search, totals over every  
customer); the system's header (gear, ⋯ menu), status pills, filter  
sheet and the PC table with the account beside it. kit/dn-v2.css holds  
the system's token values (input border, links, focus, disabled  
buttons), linked only with ui_v2 on. No migration, no data change.

## 19.0.1.129.45

19.0.1.129.45 («Rendiciones» and «Casos» on the design system, behind  
ui_v2, controllers/rendiciones_v2.py, views/rendiciones_v2.xml): the  
/rendiciones hub (routes to settle and settled, per driver), the route's  
own settlement screen /rendiciones/ruta/<id> (instead of the Odoo form),  
/casos with its case screen, /casos/cargos and /rendiciones/comprobantes  
instead of the backend menus. Every action calls the backend's own  
method as the user («Reabrir» now asks first). No migration.

## 19.0.1.129.46

19.0.1.129.46 (owner, 26/11/2026): the «lista 3» / «lista 4» products  
(product.template.distri_lista_personal, models/lista_personal.py,  
editable on the product form) show as two sections «Lista 3» and  
«Lista 4» on /pedido (staff), «Nueva venta»'s picker and its embedded  
catalog, and are accepted on submit, only for Administración, Gerencia  
and Sistemas; never published, never for anyone else. Their order  
lines keep the product's own sales price (no price list rule).  
migrations/19.0.1.129.46 marks the existing products by name  
(«… - lista 3» / «… - Lista 4»).

## 19.0.1.129.47

19.0.1.129.47 (design system, behind ui_v2): Inicio (views/tablero.xml  
tablero_v2_page: every role's tiles in labelled groups, the first one  
highlighted) and «Nueva venta» with its product picker restyled; same  
tiles, links, steps and behaviour. «Instalar la app» is no longer in  
the Ajustes sheet of visitors (public user). No migration.

## 19.0.1.129.51

19.0.1.129.51 (owner): «Mi correo» in «Ajustes» (controllers/correo.py,  
models/correo_verificado.py, views/correo.xml): staff confirm their  
e-mail with a 6-digit code (hash only, 15 min, 5 tries, 3 an hour);  
«¿Olvidaste la contraseña?» on the login page mails a single-use 1 h  
link to a confirmed address (neutral answer, rate limited); «Equipo»  
shows who confirmed one (masked but for Sistemas). Every mail carries  
an explicit sender from mail.default.from. New models and columns  
only: no migration.

## 19.0.1.129.52

19.0.1.129.52 (owner, 26/11/2026): «Listas y accesos» (/listas,  
controllers/listas.py, models/listas_distri.py, views/listas.xml) for  
the new group «Listas y accesos de distribuidores» (security/  
listas.xml, Gonzalo and Ale): customer categories 1-6, cigarette prices  
of Lista 2/3/4, web access by CUIT, CSV initial load. «Distribuidoras»  
is renamed «May farmacia y varios» and every list is found by  
product.pricelist.distri_clave; the post-migrate restructures the  
lists (chained: cigarette list -> May -> General), creates «Lista 2 +  
May farmacia», reactivates Lista 3/4 and fills the group. New internal  
users get Odoo notifications in the inbox only (models/notificaciones.py).  
Also: a pending receipt («done») whose order's issued invoices are already  
paid in full resolves by itself at the visit sync and in the hourly cron,  
closing its open charge to the driver (models/comprobante_pendiente.py).

## 19.0.1.129.53

19.0.1.129.53 (owner, 26/11/2026): «Nueva venta» on the PC, «estilo  
planilla» (/nueva-venta/planilla, controllers/nueva_venta_pc.py,  
views/nueva_venta_planilla.xml, static/src/nueva_venta/planilla.*),  
behind nueva_venta + ui_v2: keyboard-first lines table, the 4 exits,  
and the counter sale's delivery and payment plus «Cobrar» on the same  
screen through the existing endpoints (/nueva-venta/crear,  
/deposito/entrega, distri.cobro.collect). /nueva-venta opens it on a PC  
(>= 1024 px, fine pointer) unless the device chose «Ver versión  
celular». No model change, no migration.

## 19.0.1.129.54

19.0.1.129.54 (owner, 26/11/2026): «Novedades» (/novedades,  
/novedades/<slug>, controllers/novedades.py, views/novedades.xml,  
static/src/kit/novedades.css), staff only, with an Inicio tile for  
every internal user (before «Capacitación», «Nuevo» badge for 14  
days). First entry: the «Nueva venta» selling guide (the training  
poster, re-laid out for the phone), with «Compartir por WhatsApp» and  
«Copiar link». A link opened logged out goes to the login and back.  
Read only: no model change, no migration.

## 19.0.1.129.55

19.0.1.129.55 (owner, 26/11/2026): the aggregate customer debt (sum  
of every customer's balance, count of debtors, sum footers over  
several customers) only for gerencia, administración and Sistemas/the  
owner: one rule, models/cuentas_app.py ve_total_deuda (/cuentas now  
counts the owner too). The backend «Total» footers of the partner  
balances (views/partner.xml) and of «Cuenta corriente › Movimientos»  
(views/cuenta.xml) move to views restricted to those groups. Every  
customer's own balance stays for everybody. Display only: no data  
change, no migration.  
Same build, «Listas y accesos › Precios de cigarrillos» (owner): the  
grid lists only what is priced per list («precio por lista  
obligatorio», a Lista 2/3/4 price or a linked May product; «Ver todos»  
shows the rest); clearer «Copiar precios» buttons and help text; a  
read-only «May» column (first, then Lista 4, Lista 3, Lista 2) with the  
price of the plain «May …» product linked to the cigarette, to see  
where Lista 3/4 come from. Plain «May …» products link on «Vincular  
productos May» (own section, one per cigarette) through the existing  
distri_cigarrillo_ids; the link changes no price. Phones get one card  
per cigarette instead of the wide table (static/src/kit/listas.css).  
No migration.

## 19.0.1.129.56

19.0.1.129.56 (owner, 27/11/2026: «cerrar la operación de mostrador en  
una pantalla» and «sacar los botones de Presupuesto y Facturación»).  
«Nueva venta» on the PC (controllers/nueva_venta_pc.py, views/  
nueva_venta_planilla.xml, static/src/nueva_venta/planilla.*), reviewed  
against the quotation form: the steps of the sale on top (where it  
stands), the customer's balance next to his list, the delivery's main  
button always in sight, «Cuenta corriente» as a way to pay, the remito  
to print or share on the summary. «Corregir la venta» («agregar o  
sacar algo a último momento», /nueva-venta/planilla/corregir/<id>): a  
counter sale loaded and not delivered yet is cancelled by the existing  
«Anular venta» (credit note, goods back in stock) and its customer and  
lines come back to load it again, changed; a confirmed order and its  
invoice are never edited (models/bloqueo_factura.py).  
New parameter distri_pedido.ocultar_presupuesto_factura (models/  
entradas_viejas.py, views/entradas_viejas.xml), OFF by default: with  
it on, everybody but Sistemas, the owner and Gerencia stops seeing  
the «PRESUPUESTOS» app, Ventas › Cotizaciones / Pedidos / A facturar,  
Facturación › Clientes › Facturas and «Crear factura» on the order  
form. Menus and buttons only: no access right, group or record changes.  
«Facturación directa de servicios» gets its own menu (Facturación ›  
Clientes › «Facturas directas de servicios», its group only). No model  
column, no migration, no data change.

## 19.0.1.129.57

19.0.1.129.57 (general test run of 27/11/2026). No change in this  
module: the version only names the release. distri_tema 19.0.1.1.2:  
the public /web/manifest.scoped_app_manifest asked without app_id or  
path answers 400 instead of 500 (controllers/webmanifest.py). No model  
column, no migration, no data change.

## 19.0.1.129.58

19.0.1.129.58 (prod, 27/11/2026: a legitimate BPN receipt refused as  
«comprobante repetido»). The operation stored on a receipt card and on  
a supplier payment, and compared between them, keeps the letters of a  
bank's alphanumeric id (models/cobros.py operation_key): «ORD6LEN8MZRK…»  
and «ORD6LEN8M3YV…» no longer collapse to «683130». Purely numeric ids  
(Mercado Pago) and every match against the Mercado Pago report keep  
the digits as before; operation_close accepts no slip on a code with  
letters. Migration: a stored operation that is the collapsed digits of  
its receipt's alphanumeric operation gets the full code. No new column.

## 19.0.1.129.59

19.0.1.129.59 (owner, 27/11/2026: «como podían en Odoo»). «Nueva venta»  
(phone and PC layouts): administración (gerencia implies it) and  
Sistemas change the unit price of any cart line (the customer's list  
price stays the default) and create a product on the spot («Producto  
nuevo»: name, price, quantity; POST /nueva-venta/producto, sudo behind  
the role, unpublished so /pedido's customer catalog never shows it,  
category «Varios»). The typed price is the line's price_unit on every  
exit (written before confirming, packing or invoicing), with a chatter  
note on the order (list price → new price, who) and on the product.  
Sellers see nothing new and a post with prices is refused (403). New  
columns (plain, no migration): sale.order.line.distri_precio_manual  
(such a line is left out of «Actualizar precios» and list changes) and  
product.template.distri_nueva_venta_creado. Kit files change: their  
URLs carry a new version on their own (controllers/kit.py kit_version).

## 19.0.1.129.61

19.0.1.129.61 (venta-flexible, slice S1a; 129.60 is taken by the  
pasar-pedido branch). Everything behind the new parameter  
distri_pedido.venta_flexible, OFF by default: with it off nothing  
changes. New group «Ventas: edición total» (security/grupos.xml,  
grupo_venta_edicion_total; models/venta_flexible.py), implied by no  
group and assigned by hand: it will be the only one that edits a sale  
that already has its voucher (nothing uses it yet). With the flag on,  
«Ya entregado» of «Nueva venta» dates the voucher on the day of the  
sale, as the remito and its stock movements already were, and no day  
typed means today; a sale of another year is numbered by Odoo in that  
year's series (0001/YYYY/NNNNN). That series starts after the last  
number it has in the Odoo Online history (distri.cuenta.movimiento:  
0001/2025/04521 -> 04522; models/factura_numeracion.py), and the  
backdated voucher with no payment term is due on the day of the sale.  
No new column, no migration.

## 19.0.1.129.62

19.0.1.129.62 (venta-flexible, slice S2a; flag OFF: nothing changes).  
The writer sale.order.distri_editar_venta (models/venta_flexible.py):  
with the flag on, a member of «Ventas: edición total» changes the lines  
of an unpaid sale that already has its voucher, in one savepoint. The  
remito stays done and is the same one: each changed line moves the  
stock by its difference on its done move (lowering and removing write  
the move first, raising the order line first; a removed line stays at  
0, a new product is a new move in the same remito; core's  
skip_procurement, so no second remito). The voucher is not regenerated  
yet (S2b) and no screen calls the writer: the flag stays OFF in  
production. The 129.49 lock is untouched. No new column, no migration.

## 19.0.1.129.63

19.0.1.129.63 (venta-flexible, slice S2b; flag OFF: nothing changes).  
The writer brings the voucher along: the same record with the same  
number is reopened, its changed lines brought to the order, and posted  
again (no credit note, no second document). `fecha` changes the day of  
the sale on voucher, remito and stock movements together; a day of  
another year is refused before anything is written (the number carries  
its year: void the sale and load it again). Every sale that cannot be  
edited answers with its reason (credit note, voucher of two orders,  
being packed, Mercado Pago, parcel, settled return, visited stop); a  
pending stop takes the new amount. The diff goes to the chatter of  
order, voucher and customer, and no user changes or deletes it: new  
column mail.message.distri_venta_editada (boolean, no migration). A  
paid sale is still refused (S4a) and no screen calls the writer: the  
flag stays OFF in production.

## 19.0.1.129.64

19.0.1.129.64 (venta-flexible, slice S4a; flag OFF: nothing changes).  
The paid sale. New nullable column account.payment.distri_sale_order_id  
(no migration): the sale a payment was collected for, written by the  
depot delivery, the route settlement and the driver's cash; an older  
payment is found by its memo. A payment that is settled (box settled,  
session closed or booked, driver's cash, not cash) is never reopened:  
the writer takes off the voucher what was applied, regenerates it and  
puts it back, own voucher first and the remainder on the oldest open  
ones (models/imputacion.py, called by the writer only; every other  
collection applies oldest first as before). A sale whose payment is in  
an open box is refused until 129.65.

## 19.0.1.129.65

19.0.1.129.65 (venta-flexible, slice S4b; flag OFF: nothing changes).  
The paid sale whose cash is still in an open box: the writer rewrites  
that same payment to what was really collected (same record, number  
and entry; zero voids it keeping its number), its «cobro» movement of  
the cashier's open session takes the new amount in place  
(distri.caja._refresh_own_collection, models/venta_flexible_pago.py)  
and the visit of the depot box follows. Only the owner of that open  
box edits such a sale; once it is settled the payment is frozen as in  
129.64. No new column, no migration.

## 19.0.1.129.66

19.0.1.129.66 (venta-flexible, slice S4c; flag OFF: nothing changes).  
Owner, 29/11: «que se pueda editar todo». «Editar venta» takes every  
circuit sale: a visited stop, a settled route, a transfer or Mercado  
Pago payment, a parcel, a return or credit note, cash in another  
person's open box. Frozen money is only re-applied; a route keeps its  
totals. Still refused: an order being packed or handed to another  
route, and a returned line below what came back or at another price.

## 19.0.1.129.67

19.0.1.129.67 (venta-flexible, slice SU; flag OFF: nothing changes).  
One button, one screen: «Volver a borrador» on the voucher and on the  
order, for «Ventas: edición total» only, opens distri.venta.editar.wizard  
(models/venta_flexible_pantalla.py, views/venta_flexible.xml): products,  
day and what was collected; «Confirmar» is one call to the writer,  
«Descartar» leaves nothing. Two transient models, no migration.

## 19.0.1.129.68

19.0.1.129.68 (venta-flexible, slice SU2; flag OFF: nothing changes).  
«Volver a borrador» where the staff work: the order screen, the  
voucher, its row in «Cuentas», the done page of «Nueva venta» and its  
PC summary carry a control bar as a form of the system (buttons at the  
top left, state at the top right: «Volver a borrador», «Cancelar  
venta», «Nuevo»). The button opens /pedidos/<id>/editar  
(controllers/editar_venta.py), the kit face of the same wizard:  
«Confirmar» and «Descartar» in the bar. «Corregir la venta» of the PC  
layout goes to that screen for the editors. No model, no migration.

## 19.0.1.129.59.1

19.0.1.129.59.1 (quick tranche on production 129.59, 29/11/2026). The  
"version" key stays 19.0.1.129.59: Odoo refuses a manifest version of  
more than 5 parts (odoo.modules.module.adapt_version), and nothing here  
needs a migration script.  
#6 «Nueva venta»'s last page (phone and PC) offers «Enviar a la  
empresa» again (lost in 129.35; marked sent through /pedido/<token>/  
enviado-empresa) and «Enviar al cliente» on every live sale, counter  
and «Ya entregado» ones too. #5 GET /listas reads the customers'  
categories in one batch (models/listas_distri.py _categorias) and only  
the 200 rows it shows. #13/#14 the driver's visit shows each line's  
unit price and subtotal and «Ver / imprimir remito» (GET  
/reparto/api/remito: the route's driver or administración, the report's  
own check on top); the remito takes off what the driver reported as  
returned on the stop; the order card offers «Remito PDF» to who may  
print it. #10 opening an order in /armado no longer takes it: only  
«Empezar a armar» (the former «Tomar pedido») does. The typed WhatsApp  
of an order goes to a customer without one on assignment and on  
confirmation (never over a number, a staff number or another  
customer's). No model column, no migration, no data change.

## 19.0.1.129.69

19.0.1.129.69 (owner, price lists v2). Base lists, each price loaded  
once: «Sarandí Lista 2/3/4» (the former Lista 2/3/4 records, only the  
Tabacalera Sarandí cigarettes), «May cigarrillos» (new: single wholesale  
price cigarettes, papers, filters, tobacco), «May general» (the former  
«May farmacia y varios») and «General», chained Sarandí N -> May  
cigarrillos -> May general -> General: a cigarette without a price in  
the customer's lists takes General, «Cigarrillos a presupuestar» leaves  
the chain. A customer has two settings, «Cigarrillos» (Ninguno / Sarandí  
2, 3 or 4 + May cigarrillos) and «May general» (no / sí): 8 lists,  
General, «May general» and six combination lists «Sarandí N» / «Sarandí  
N + May general» made of rules «based on» the base lists, kept in sync by  
distri.listas (models/listas_distri.py). New product.pricelist.distri_clave  
values (no column). /listas shows the two settings, the cigarette grid  
gets a «May cigarrillos» column and «Nueva venta» lets administración  
pick the two settings per sale. Migration 19.0.1.129.69 moves the  
single-price rules of Lista 2/3/4 to «May cigarrillos» and the Lista 2/3/4  
customers to «Sarandí N + May general», same prices.

## 19.0.1.129.71

19.0.1.129.71 (owner): sale lines grouped by the price list their price  
came from. New stored sale.order.line.distri_origen_precio (general /  
especial / distribuidora, models/origen_precio.py), resolved through  
the «based on» chain down to the list whose own rule matched; a typed  
price keeps the origin of the list price it replaced; repricing  
recomputes it. The remito (single, route batch, driver's «Ver /  
imprimir remito») shows «Lista distribuidora / especial / general»  
headings with subtotals only when a sale mixes lists; the order screen,  
the venta-flexible edit page and «Nueva venta» (phone and PC) do the  
same for gerencia, administración and sistemas only. Migration

## 19.0.1.129.71

19.0.1.129.71 (pre) creates the column empty: no recompute of the  
history, older lines are resolved best-effort on read, never written.

## 19.0.1.129.72

19.0.1.129.72 (owner, supersedes 129.70's standalone «Especial»  
category): «Precio especial» is a checkbox of the customer, combinable  
with anything. «Categoría» General / Distribuidoras (Cigarrillos and May  
general as before) plus the checkbox: 16 lists, lookup Sarandí N -> May  
cigarrillos -> May general -> Especial -> General. General + Especial is  
the «Especial» list itself; seven new combination lists («May general +  
Especial», «Sarandí N + Especial», «Sarandí N + May general +  
Especial») of rules «based on» the base lists with Especial as next  
layer (May general becomes a mirrored base list). /listas and the  
«Nueva venta» chooser get the checkbox; «Lista asignada» names the  
combination. The PC planilla keeps the rows in entry order: a small  
origin tag per row and the per-list subtotals above the total (phone  
cart and remito keep the grouped layout). New distri_clave values (no  
column). Migration 19.0.1.129.72 creates the lists; the «Especial»  
customers keep their list (now General + checkbox), no price changes.

## 19.0.1.129.73

19.0.1.129.73 (users' complaints): «Cuentas» opens an invoice or a  
credit note on what was sold (products, quantities, unit prices,  
subtotals, total) through the shared views/fichas.xml ficha_lineas,  
with the price-list headings for gerencia, administración and sistemas  
(models/origen_precio.py lineas_de_factura, also used by  
/facturas/<id>); journal, debit/credit and balance go under «Más  
datos». Parcels get «Pago en destino» (it never existed as a field: only  
as a note in some customers' names): new sale.order  
distri_pago_destino / distri_pago_destino_monto (blank = the order's  
total) from «Nueva venta» (phone and PC) or the order's «Encomienda»  
group, shown to the driver to tell the carrier, and new distri.parcel  
cod_amount / cod_state («A cobrar en destino» -> «Cobrado en destino»  
-> «Rendido», marked by administración, tracked). No money moves: the  
payment is registered as usual when it arrives. New columns only, no  
migration.

## 19.0.1.129.74

19.0.1.129.74 (owner, «los módulos se sienten como unidades estancas»):  
on the kit lists the whole card opens its detail, not only its number:  
one pattern in static/src/kit/dn.css (.dn-tap card, .dn-tap__a link  
stretched over it with hover/press/focus and an aria-label; the card's  
buttons stay above it) on «Mis ventas», «Revisar», AgilPedido,  
«Depósito» and the route screen of «Rendiciones», whose visits,  
undelivered orders and return credit notes open /pedidos/<id> and  
/facturas/<id> (and go back to the route). «Rendiciones» gets «En la  
calle» (routes assigned or on the road); an order's «Reparto» row opens  
the route's visits once it left. No migration.

## 19.0.1.129.75

19.0.1.129.75 (venta-flexible, slice S3): one allocation rule for every  
collection (models/imputacion.py). distri.route._apply_oldest_first is  
now account.payment._distri_aplicar: with distri_pedido.venta_flexible  
ON the cash of a visit (depot delivery, route settlement, the driver's  
cash) goes to the voucher of its own sale first, then to the oldest  
open ones, then stays as credit; «cobrar» and a card apply the chosen  
voucher through the same rule. No sale or voucher named («a cuenta», a  
customer merge, a supplier payment): oldest first, as always. Flag OFF:  
every caller as 129.74. Nothing already applied is moved. No migration.

## 19.0.1.129.76

19.0.1.129.76 (venta-flexible, slice S5a): one guard  
(models/venta_flexible_guard.py). With the flag ON the voucher of a  
sale and the lines of its order change only inside the writer («Volver  
a borrador»): reset, cancel, a write of state, date or lines, backend  
«Revertir» and backend «Cancelar» of the order are refused for  
everybody, the superuser and the REABRIR_OK / LINEAS_OK keys included  
(so «Rearmar» is refused with the flag ON). «Devolver» keeps its credit  
note and stock return. Flag OFF: the 129.49 lock as before. Refuses  
only; no column, no migration.

## 19.0.1.129.77

19.0.1.129.77 (venta-flexible, slice S5b; owner, 30/11: «todo pasa por  
Volver a borrador»): with the flag ON «Anular venta» of a sale with its  
voucher is the writer's edit to zero (models/venta_flexible_anular.py:  
no credit note, no stock return), «Rearmar» is refused and hidden, and  
only the editors correct a sale. Flag OFF: 129.74. No column.

## 19.0.1.129.78

19.0.1.129.78 (venta-flexible, slice S6, first part): with the flag ON  
the voucher of a sale is called «Comprobante» on the kit screens of the  
sale (order, voucher, customer) and in the refusals  
(models/venta_flexible_texto.py, `rotular`); its number is untouched.  
«Venta sin registrar» and «Ajustar saldo» are not offered for new cases  
(owner, 30/11): buttons out of the views, actions refused; existing  
documents and balances as they are. Flag OFF: 129.74. No column.

## 19.0.1.129.79

19.0.1.129.79: «Nota de crédito del repartidor» (models/  
nota_credito_repartidor.py, distri.route.credit): from the visit screen  
(app5.js; app3.js carries «credits» in the visit payload, one uuid each)  
the driver gives a credit for rotura / devolución (a line of the order or  
of an earlier sale, qty × price editable down) or error de precio / otro  
(amount and note). Owner, 30/11: ONE «¿Devolvió algo?» block (Devolución,  
Rotura, Error de precio, Otro); the picker shows this order's products,  
«Es de otra compra» the earlier ones; a Devolución of this order stays the  
visit's return (distri.route.return, as before); a Rotura never goes back  
to stock (no DEV). «A confirmar» it already lowers what the visit  
collects (expected_balance, the v2 due), so the driver is not short; at  
/rendiciones/ruta/<id> administración or gerencia confirms it (DEV stock  
return, out_refund posted with DIRECTA_INTERNA and applied to the sale's  
own voucher first, imputacion.imputar) or rejects it with a reason. The  
route is not settled while one is pending. New table and a stored  
column on distri_route_stop (computed on update).

## 19.0.1.129.80

19.0.1.129.80 (owner + user group): the customer's debt where the sale  
is decided (models/deuda_alerta.py). «Sirena roja»: the net balance  
(_distri_account_balance), the open documents and the oldest one, red,  
in «Nueva venta» (phone and planilla, DN.deuda), on the order screen  
and on the cards of «Pedidos para revisar»; «Al día» / «A favor» when  
nothing is owed; every daily role, never packers or drivers; the  
129.55 total stays restricted. «Reclamar por WhatsApp»: wa.me with the  
text of «Ajustes de deuda» (Cobros). «Aprobar solo pedidos sin deuda»  
(default ON): a /pedido order of a customer at zero or in favour is  
confirmed on arrival («Aprobado solo: sin deuda»). «Pausar» on the  
order screen (administración, gerencia) is the existing hold  
(distri_retenido): out of the packer's queue until «Liberar». New  
wizard model only; no column, no migration.

## 19.0.1.129.81

19.0.1.129.81 (owner, 30/11): «Tiene cuenta» on the debt alert  
(models/tiene_cuenta.py): «Marcar: tiene cuenta» / chip «Tiene cuenta  
· quién dd/mm» with «Quitar», POST /clientes/<id>/tiene-cuenta, for  
the roles that see the debt on a customer they reach; chatter line on  
the customer; «Clientes con cuenta» under Cobros. RECORD ONLY: the  
alert, «Aprobar solo pedidos sin deuda» and the approval flow do not  
read it. Three new res.partner columns (added on update).

## 19.0.1.129.82

19.0.1.129.82 (owner, 30/11): driver app (/reparto). «Rutas anteriores»  
is a small link in the header of every main screen (no route, «Control  
de carga», «Orden de las visitas», visits, «Ruta cerrada»; app3.js),  
«Necesita conexión» without signal; no longer in the footer nor under  
«Más opciones». The «Mis comprobantes a reclamar» block leaves Mi  
reparto (app5.js): Inicio shows them and opens #reclamar, which stays.  
Static files only; no column, no migration.

## 19.0.1.129.83

19.0.1.129.83 (owner, 30/11): Inicio (ui_v2). «Mis comprobantes a  
reclamar» is folded by default (views/tablero.xml, a <details>): the  
card shows the title, the count and the hint, with «Ver los N ›»;  
tapping it opens every receipt (no 5-row split, RECLAMAR_MAX gone).  
No JavaScript; no column, no migration.

## 19.0.1.129.84

19.0.1.129.84 (owner, 30/11): S00595. A sale voided with «Anular venta»  
and confirmed again invoices on the confirmation, as at the end of  
packing: the voided sale's cancelled invoice no longer blocks it  
(models/factura_armado.py, only on action_confirm). The remito zeroed  
by «Anular venta» is no longer listed (models/remito.py): not in the  
printed number, nor in any remito text; an order with only that one  
prints its lines as asked, not $0. No column, no migration.

## 19.0.1.129.85

19.0.1.129.85 (owner, 30/11): «Editar venta» changes where the sale is  
delivered (S00595). New writer key `entrega`: the customer itself or one  
of its addresses (models/venta_flexible_entrega.py); another customer's  
address is refused (changing the customer stays for 129.86). The order  
takes the commercial partner as its customer and the chosen address;  
remitos (done ones included) and the voucher take it in place, same  
number, no reset, no stock move; invoicing address, terms and balance  
untouched. «Entrega en: … → …» in the diff; driver-phone hint; a new zone  
is only told. The backend dialog and /pedidos/<id>/editar get a «Punto  
de venta / Entrega» select. Guard (flag ON): partner_id and  
partner_shipping_id of an order with a live voucher change only in the  
writer. Wizard column entrega_id (transient); no migration.

## 19.0.1.129.86

19.0.1.129.86 (owner, 30/11): «Editar venta» changes the customer of a  
sale, writer core (models/venta_flexible_cliente.py, key `cliente`,  
with `entrega` among the new customer's addresses). Same voucher and  
number (draft, customer, post; terms and fiscal position kept); price  
list follows the customer, prices stay; seller, link and receipt code  
stay. Applied money: other sales' payments back to the old customer;  
own open-box payment moved; driver «a rendir» cash re-synced; settled  
money moved by an internal «Traspaso entre clientes» entry (journal  
TRCL, created on first use). Refused: generic/archived/other company,  
same customer, return or credit note, fiscal-document journal. Route  
on the road: «avisale al repartidor». Chatter on both customers. The  
screen comes in 129.88; no column, no migration.

## 19.0.1.129.87

19.0.1.129.87 (owner, 30/11): the screen of the customer change, on  
/pedidos/<id>/editar and the backend dialog. «Cliente» picker (the  
«Asignar cliente» search, /pedidos/<id>/editar/clientes); the «Punto  
de venta / Entrega» select follows the customer picked. Before  
«Confirmar»: refusals (block it), the «ruta de <driver>» warning, the  
money that moves in words (`_distri_editar_cliente_dinero`) and the new  
price list with «Usar precios de la lista de X» (prices on the screen  
only). «Ver / editar contacto ›» opens /clientes/<id>/editar?volver=  
and comes back to the sale (whitelisted return). Link, receipt code  
and seller stay. Wizard column cliente_id (transient); no migration.  
Owner, 30/11: on a customer change any amount applied to the voucher  
follows the sale (a payment not linked to any sale moves by the  
«Traspaso entre clientes» entry, applied amount only); only a payment  
of another sale of the old customer (link or memo) goes back to him.

## 19.0.1.129.88

19.0.1.129.88 (owner, 30/11): «Preasignada / Confirmada» on the  
customer's price list in «Listas y accesos» (models/lista_confirmada.py).  
The hidden lists the move to the new lists gave (129.69/129.72) are  
«Preasignada» (migration; production expects 33). A list applied in  
/listas («Aplicar», «Carga inicial»), «Habilitar revendedor» or the new  
«Confirmar lista» by the group is «Confirmada» (who, when, chatter);  
any other change of the list makes it «Preasignada» again, plain  
General clears it. /listas: filter «Sin confirmar (N)» and a chip per  
row. «Editar venta» does not touch it. Three new res.partner columns.

## 19.0.1.129.89

19.0.1.129.89 (owner, 30/11): «Listas y accesos» cleanup. One header
(«Listas y accesos») and a segmented control Clientes / Cigarrillos /
Accesos web on the three tabs; «Carga inicial» is out of the
navigation (/listas/carga stays). The list filter drops the
«… + Especial» combinations («Precio especial» is a checkbox). The
cigarette grid drops the read-only «May» column, the «May: $ …» /
«usar precio del producto May» hints and the «Sarandí 3/4: copiar
precios» buttons; a row priced only in «May cigarrillos» shows one
note instead of three empty Sarandí boxes. No data change.

## 19.0.1.129.90

19.0.1.129.90: logins «distrineuquen-<n>»; migration gives the
hidden-list customers their portal user (create/rename).

Login n is the number of the Odoo Online code (ref ODOO-<n>) or the
partner id; «Crear acceso» uses it instead of the CUIT and fails loudly
when the login is taken. The 129.90 migration creates the missing portal
users (random password, never shown) and renames the existing ones,
keeping password and active state; taken logins are skipped and logged.

## 19.0.1.129.91

19.0.1.129.91 (owner, option A, 30/11/2026): «May general» fed from the
AgilPedido «May …» rows.

AgilPedido has no price lists: the wholesale price is a row of its own whose
name starts with «May » («May Actron 400 x 10» = «Actron 400 x 10» at the
wholesale price). At the end of every catalog sync (catalogo_agil.py
_distri_aplicar) each visible «May X» row whose base row «X» is visible too
(same name once «May » is dropped, compared without accents, case or
punctuation; AgilPedido ids carry no codigo, so the name is the only key)
gives the temporary product of «X» one fixed rule in «May general» at the
«May X» price.

The sync owns the «May general» rules on temporary AgilPedido products only:
it creates, updates and removes them. Rules on archived products (the legacy
rules of the products the temporary catalog replaced) price nothing, so they
are removed and logged. Any other rule (a regular product, a category) is
never touched. A «May» row without exactly one base row is listed in the
run's detail, with the closest base name when there is one. General prices,
orders and invoices are never touched.

## 19.0.1.129.92

A receipt uploaded at «Entrega en depósito» › «Subir comprobante» or from
«Mis comprobantes a reclamar» › «Subir» (/deposito/reclamar/<id>/subir, also
the Inicio row of the depot role) is credited right away, like «Subir y
acreditar» of /comprobantes, when the uploader may credit (can_credit).
models/deposito_acreditar.py wraps _distri_depot_upload: each NEW receipt of
a real customer goes through _distri_upload_credit_now (typed amount or the
one read with high confidence; never raises). The page's message says what
happened: «Acreditado: $ X a Cliente», «Subido, falta confirmar …» plus the
warnings and where to «Acreditar igual», or the defense that kept it pending.

Not credited: users without «Acreditar comprobantes» («Subido, lo acredita
administración.»), repeated files, the generic customer, and the uploader's
own receipt of an order whose pending receipt has an OPEN charge at his name
(crediting it would close his own charge). Claim resolution is unchanged.
Driver app photos (/reparto) are untouched (driver rule).

Update, same version — owner decision (Ale, 30/11): blocking the uploader's own receipt when the
order's pending receipt has an open charge at his name only piles up
receipts nobody credits. The block and its message are removed: the
receipt is credited at once and the credit may close his own charge
(replaces the 129.37 «own upload does not close own charge» rule for the
depot/claim upload path only). A charge closed by such a credit gets a
chatter line saying who credited it and from which order.

## 19.0.1.129.93

fix(distri_pedido): read Naranja X amounts from their own band; doubtful reading yields to the typed amount (version 19.0.1.129.93)

Naranja X draws the amount big and bold with a small «$» before it and raised
«00» cents. Whole-page Tesseract glued the «$» to the first digit
(«$ 8.890» -> 58.890) or read a bold «5» as «3» («$ 55.000» -> 33.000), and
every second reading repeated the mistake, so the wrong amount passed the
double check as «Leído» (high).

- ocr_comprobante: for Naranja X receipts, the line of the amount (between
  «Enviaste» and the date) is read again alone as digits, at three margins
  and with the English and Spanish models; when at least three of the six
  readings agree (and no other amount as often) that is the amount, and it
  counts as the double check. Measured on 465 production Naranja X photos
  with a known amount (typed or matched income): 456 right / 7 wrong marked
  high before, 465 right / 0 wrong high after.
- comprobante_subir: an uploaded receipt whose amount differs from the
  typed one keeps the typed amount when the reading is doubtful (low/none),
  or when a pending MP income of exactly the typed amount is within 5
  minutes of the receipt time and the receipt is not addressed to another
  account. A sure reading still wins otherwise (a typed 4.000.000 for a
  $ 400.000 receipt). A matched/credited/closed receipt never changes amount.
- «Importe distinto» note now says «Quedó el cargado» or «Quedó el leído»
  (new computed distri_amount_typed_kept / receipt_amount_typed_kept).

## 19.0.1.129.94

feat(distri_pedido): compact contact search with folded filters; the customer card's long address no longer covers its label (version 19.0.1.129.94)

Slice S1 of the «Contactos» redesign (group asks of 29/11). On a 390 px
phone the filter chips and three selects pushed the first contact to the
bottom edge of the screen.

- /contactos (views/contactos.xml contactos_page): the search box comes
  first; the chips and the Localidad/Tipo/Cartera selects fold under a
  «Filtros (n)» button (details/summary, closed by default, works without
  JS, with «Aplicar filtros» inside). The active filters show under the box
  as small tags; each one links to the list without it
  (ContactosController._activos). The results follow the form and
  «Nuevo contacto» moves below them.
- static/src/kit/contactos.js: after a live search the tags and the count
  are drawn again from the form (activeTags); a tag's «×» clears that filter
  and searches at once; «Aplicar filtros» also folds the block; «Ver más»
  is inserted after the list so «Nuevo contacto» stays last.
  /contactos/buscar (JSON) is unchanged.
- /clientes/<id> (fichas.css): deposito.css keeps `.dp-kv dd` on one line
  for amounts, and its `minmax(0,1fr) auto` grid squeezed the label column,
  so a long address printed over «Domicilio». Only the card's
  `.dp-kv.fi-kv` now uses `auto minmax(0,1fr)` with the label on one line and
  the value wrapping; the other `.dp-kv` (sale card, depot) are unchanged.
- Edit/new contact form (contactos.css): the WhatsApp «código de área» and
  «Número» inputs line up at the bottom when the long label wraps.
- Tests: tests/test_v129_94_contactos_busqueda.py (tag distri_v129_94).

## 19.0.1.129.95

feat(distri_pedido): depot delivery cash quick answers and difference warning (version 19.0.1.129.95)

S00582: at «Entrega en depósito» the cashier typed the customer's whole balance
(«Saldo total») in «Efectivo» instead of the cash received, and the page
answered with a green «Queda al día». «Efectivo» was free text and nothing
compared it with the order.

- Three quick answers above «Efectivo» (page /deposito/entrega and backend
  wizard distri.depot.delivery): «Pagó el pedido de hoy ($ X)» fills today's
  order minus the returns, «Pagó todo el saldo ($ Y)» fills the whole balance,
  «Otro importe» clears the field (and focuses it on the page). The field stays
  editable. New wizard field `cash_mode` (order / all / other); the page posts
  it as `modo_efectivo`.
- Any difference between what is paid (cash, plus the transfer when there is
  one) and today's order shows an amber warning that explains it: «Cobrás $ C
  y el pedido es $ X: $ D van a la deuda anterior», «… quedan $ D sin pagar»,
  «… $ D quedan a favor del cliente». Only «Pagó todo el saldo» paying exactly
  the balance has no warning. It never blocks: any amount is saved.
  Shared text: models/deposito.py `depot_cash_warning` (server, backend
  `cash_warning`, page re-rendered after an error) and deposito.js
  `cashWarning` (live).
- The order's chatter line of the delivery adds «Cobro: «<modo>».» (no mode
  chosen counts as «Otro importe») and «Aviso: <warning>» when there was one.
- «Queda al día» (green) only with «Pagó todo el saldo» (`depot_cash_status`);
  otherwise the box is neutral or amber («Queda debiendo» / «Queda a favor»).
- «Deuda anterior» reads «Deuda anterior (no es de este pedido)» on the page
  and in the backend wizard.
- deposito.css: new separate rules only (`.dp-modos`, `.dp-cashwarn`,
  `.dp-debe--neutral`); `.dp-kv` untouched. The driver's app (/reparto) is
  unchanged.
- Tests: tests/test_v129_95_entrega_deposito.py (tag distri_v129_95).

## 19.0.1.129.96

feat(distri_pedido): loose customer credit is applied to real invoices; cleanup and rearmados scripts (version 19.0.1.129.96)

Owner (Ale, 30/11): a customer's credit «a cuenta» goes to his REAL invoices,
never to an «Ajuste de cuentas» (AJC), and credit of the Odoo Online history
is never applied by itself. Applying only reconciles: no entry is created and
`_distri_account_balance()` of every customer stays the same.

- models/aplicar_a_cuenta.py: posting a real invoice (out_invoice of the
  circuit, not AJC/VSR) with venta_flexible ON applies the customer's eligible
  loose credit to it, the sale's own payments first, then the oldest, with a
  chatter line. Skipped inside the sale writer (`escribiendo()`), which takes
  its voucher's payments off and puts them back itself. Covers both causes
  seen on 27/11: credit that arrived before the invoice (imputar() runs only
  when a payment is created) and a backend «Restablecer a borrador» whose
  re-post never re-applied the payment (0001/2026/08267, PCSH1/2026/00514).
- Eligible credit: a customer payment with no `distri_history_invoice_id`, not
  archived as the same payment of an Online row (`lab_payment_id`), whose memo
  names no invoice that is not in Odoo, and that is not the money of another
  sale still waiting for its voucher; or a credit note of a real sales
  journal. AJC credit notes are never used.
- Cap: the customer's loose credit first covers his Online history net and his
  open AJC debits; only the rest may reach real invoices. A payment matched by
  an AJC debit of the same amount (JONY VIDAL 1.289.000) stays as it is.
- A pair that leaves both lines open (the cap) is one partial reconcile of
  exactly its amount; otherwise core's reconcile().
- /tablero: «Pagos sin aplicar: N clientes …» banner for administración
  (count kept per database until the accounting changes), linking to
  /tablero/pagos-sin-aplicar, a read-only list of credit → invoice → amount.
- scripts/correcciones/aplicar_a_cuenta.py: the one-time cleanup, DRY-RUN by
  default (COMMIT=1 keeps it). Per customer: credit line → invoice → amount,
  balance asserted unchanged. Dry run on a 30/11 copy of production: 29
  customers, $ 9.296.092, 39 reconciliations.
- scripts/correcciones/rearmados_devolver.py: returns to stock the remitos of
  the 10 orders cancelled by «Rearmar» before 129.49 (633 units, S00427's 20
  included, owner 30/11) with `_distri_anular_devoluciones` /
  `_distri_anular_remito`, no SQL. DRY-RUN by default.

## 19.0.1.129.97

feat(distri_pedido): one account per customer with several shops; «Entregar en» in Nueva venta; relink of the Online shops (version 19.0.1.129.97)

Owner (Ale, 01/12): in Odoo Online a customer with several shops was a company
with child contacts of type «delivery»; its invoices went to «Customer, Shop»
and the debt rolled up to the customer. The import made 24 of those 25
children standalone customers (ref ODOO-<online id>), so e.g. OASIS
(0001/2026/08224, $ 208.600) and LAGO MUSTER (0001/2026/08524, $ 118.600)
showed as debtors apart from IVO LAURENTI and PAINEN BELEN.

- models/cuenta_local.py: one account per customer. The statement
  (`_distri_statement_rows`), `_distri_account_balance`, the bulk balances of
  «Contactos» (`_distri_account_balances`) and the debtor list
  (`debtor_balances`) count the items (Odoo receivable lines and the Online
  history) of the customer and of every contact whose commercial partner it
  is, archived ones included. The debtor list stays top-level. A statement
  row of a shop says «Local: SHOP · …». A customer without such contacts
  reads exactly the same items: on a 01/12 copy of production all 751
  customers without contacts kept the same balance (single, bulk, debtor),
  FIFO owed count and statement rows, byte for byte. The kit's merge refusal
  also counts archived contacts.
- «Nueva venta» (phone and PC): a customer with active shops (contacts of
  type delivery / other) gets «Entregar en»: his own address first (the
  default), then each shop with its street; an empty «Domicilio de entrega»
  takes that place's address. It is the order's `partner_shipping_id`, so
  remitos, voucher, labels, route sheet and planning use it. Anything but
  the customer or one of his active shops is refused.
- Orders made by staff (/pedido for a customer, «Nueva venta» «Mostrador» /
  «Ya entregado») and a web order when administración assigns its customer
  are delivered at the customer itself unless a shop is chosen, never at
  core's first delivery contact. `sale.order._distri_puntos_de_entrega` is
  shared with «Editar venta» (129.85), which is unchanged.
- «Contactos» › editar: with more than one shop the form lists them
  read-only with their addresses and saving never overwrites them; with 0 or
  1 the «Dirección de entrega» fields work as before.
- models/relink_locales.py + scripts/multilocal/relink_locales.py and
  relink-locales.sh: links the Online «delivery» children again as
  «delivery» contacts of their customer (both matched by ref ODOO-<online
  id>, the Online mapping is in the script). DRY RUN by default, CONFIRMO=1
  writes. Per row: shop, customer, the shop's own balance, what core's
  commercial sync overwrites and what differs and stays; a row with another
  price list, its own user, its own VAT or contacts of its own is skipped,
  never forced. Online «contact» / «invoice» children and the possible
  name / phone duplicates are only listed. On the 01/12 copy: 13 linked,
  3 skipped (the REYES MARRONI shops are on «General», their customer on
  «May general»), 1 already linked (ODOO-587), 8 contact/invoice rows left;
  IVO LAURENTI 1.427.120 → 1.635.720, PAINEN BELEN 600 → 119.200, total of
  the debtor list and of the receivable unchanged.

No column, no migration, no new data file.

Update, same version — owner decisions (Ale, 01/12): unify under one account
what Odoo Online had, plus duplicates he confirmed. No partner merge: posted
accounting is never rewritten; the duplicate keeps its items and they count
for the kept customer (archived contacts included).
- REYES MARRONI (402): its three Online shops are linked although they move
  from «General» to «May general» (`pricelist_ok`; the price-list conflict
  still stops any other row).
- Owner rows (ids of this database) in scripts/multilocal/relink_locales.py:
  ANA MAMANI QUISPE's Online invoice addresses 354 and 92 linked active as
  «invoice»; the same person twice linked as «other» and archived
  (135, 124, 125 → 136; 154 → 153; 883 → 18; 131, 145 → 144; 410 → 409);
  another address linked as an active «delivery» shop (949 → 16, 427 → 428).
  Before archiving, the duplicate hands the kept customer its WhatsApp and
  phone when he has none, and its street and town when he has no street;
  a different value stays and is reported. A duplicate's own VAT number is
  taken off (core refuses another one under the customer) and noted in its
  chatter (883: 20183049454).
- Deny list, never linked nor used as a customer: 35, 437, 34, 997, 87, 432,
  189, 24, 671.
- On a fresh 01/12 copy: 28 linked (8 of them archived), 8 Online rows left,
  1 already linked. IVO 1.427.120 → 1.635.720, PAINEN 600 → 119.200,
  ALBARRÁN 391.180 → 693.880; debtor list 244 → 241 with the same total
  (89.297.681), receivable unchanged; the 708 untouched customers without
  contacts identical. Archived duplicates do not show in «Contactos» nor in
  the customer search; their items show in the customer's statement as
  «Local: NAME».

Release integration (129.94–129.97), same version — «Aplicar a cuenta» and
the payment rule over the account family:
- models/aplicar_a_cuenta.py (129.96): the plan reads the customer's account
  family (models/cuenta_local.py): loose credit of the customer or of any of
  his contacts (archived included) pays real invoices of any of them; the cap
  is the family's Online net plus its open AJC debits, as
  `_distri_account_balance` counts them; a memo is checked against the
  family's invoices. `_candidatos` groups by the commercial partner, so the
  alert and the cleanup script list the customer, never a shop apart. Same
  rules otherwise (no AJC/VSR, Online history, cap, savepoint).
- models/imputacion.py `imputar`: the open vouchers of the whole family of
  the commercial partner, oldest first; a customer without contacts searches
  exactly the same domain as before.
- Core already moves a shop's posted items (partner of the lines) to the
  customer when the shop is linked (account res.partner.write), so after the
  relink the shops' invoices and payments are the customer's lines; the
  family matters for items still on a contact (payments registered to a
  shop, and its Online history, which stays on it).
- Tests: tests/test_v129_97_aplicar_familia.py (tags distri_v129_97,
  distri_v129_97_familia).

## 19.0.1.129.98

19.0.1.129.98 (owner): «Instalar la app» is always in the «Ajustes» sheet
of logged-in customers and staff (views/kit.xml dn_ajustes,
static/src/kit/ajustes.js paintInstall). Android Chrome often fires no
beforeinstallprompt, so the block stayed hidden and nobody saw it. Now:
with the deferred prompt the button calls prompt() as before; running
installed already shows «Ya tenés la app instalada.»; iPhone shows the
Safari tip; otherwise the button shows the manual steps (Chrome menu ⋮,
«Instalar app» / «Agregar a la pantalla principal»), or «Abrir en Chrome»
inside an in-app browser (WhatsApp, Instagram, Facebook, Android
webview). Visitors still get no block and no manifest (129.47).
static/src/kit/ajustes.css: `.dn-aj [hidden]` wins over the flex display
of the sheet's sections and buttons. Tests:
tests/test_v129_98_instalar.py (tag distri_v129_98). No migration.

## 19.0.1.129.99

19.0.1.129.99 (owner): «Pago confirmado» (✓) on the customer statement for
every payment of a confirmed Mercado Pago report income (kind «income»,
state «confirmed», not reversed), e.g. registered by action_confirm or the
board, not only for verify cards the audit marked «verificado». In prod
155 of 334 report-confirmed payments in 14 days showed without it.
models/estado_cuenta.py `_distri_statement_rows`: such a row is
`confirmed` and never `audit_pending`; a verify card still «pendiente»
loses to the confirmed income of the same payment (the audit only lags
behind the report). A reversed income (refund/chargeback) confirms nothing.
`card_id` prefers the confirmed income card (it carries the receipt and the
operation), else the card linked before; «Ver tarjeta» and the app's card
detail follow it. Tests: tests/test_v129_99_estado_confirmado.py (tag
distri_v129_99). No migration.

## 19.0.1.129.100

19.0.1.129.100 (owner): whoever uploads a receipt from «Comprobantes» leaves
it credited at that moment; nothing stays in «Para acreditar» / «Esperando
reporte MP» for a missing step. (1) With distri_pedido.verificacion_v2 the
multi-file upload (static/src/comprobantes/comprobantes.js sendEach) now
sends «acreditar» with each file when the user may credit
(data-comp-credit), so each one is credited like a single upload; the
button says «Subir y acreditar N», each thumbnail and result shows its own
answer. In prod 5 receipts uploaded together stayed uncredited. (2) When
only the amount stops the credit (not read, read with doubt, typed differs
from read: `_distri_amount_warnings`), `_distri_upload_credit_now` adds
«confirm_amount» to the «aviso» result, the question
`distri.mp.collection._distri_amount_question` builds («No pude leer el
importe del comprobante. ¿Confirmás $ 1.432.750 para <cliente>?»). The
screen asks it on the spot: «Sí, acreditar» and «Corregir importe» post
/comprobantes/<id>/acreditar with the new «confirmado_importe», which
reaches `_distri_credit(confirmed_amount=True)`: only the amount warnings
are confirmed (recorded in the card's «Acreditado por X … Advertencias
confirmadas»), any other warning still needs «Acreditar igual»; every
error of `_distri_credit_review` stays. Unanswered, the receipt stays
pending as before. The no-JavaScript result list shows the same question.
`_distri_amount_issue` holds the «cargado contra leído» rule both use (the
warning texts are unchanged). Customer-sent, unknown-sender, chat-import,
WhatsApp-forward and depot flows are unchanged.
(3) Report ↔ credited receipt (owner, prod 02/12: credited cards stayed
«sin_transferencia» although the report had the transfer). Bank «cvu»
incomes carry no payer name, CUIT or customer and another operation id,
and the receipt is credited minutes to hours after the transfer, so no
level tied them and «near» always goes to «Revisar». New level «bank»
(models/acreditar.py `_distri_bank_fits`, after «customer», before
«near»; LEVEL_LABELS, auditoria.py CASCADE/LEVEL_TEXT): same amount
(AMOUNT_TOLERANCE), the income has no payer and no customer (or names the
card's customer), dated from BANK_BEFORE (24 h; 3 days when it names the
customer) before the credit to BANK_AFTER (15 min) after it; the card's
operation number only rules it out when the income is not a bank
transfer. It ties (`_tie_credited`, no payment) only when the pair is
unique both ways (`_distri_bank_unique`: every pending or untied
confirmed income in the window, every credited card waiting for its
transfer); else «Revisar» as before. Both the report import
(`_match_credited`) and the audit (`_untied_state`) use it; the audit then
resolves «sin_transferencia» by itself. With verificacion_v2 the round
amount hold still applies (a round amount tied without the operation
waits for a person). 24 h: the latest real case was credited the next
morning (~17 h); wider windows meet older same-amount transfers of other
customers. Tests: tests/test_v129_100_acreditar_al_subir.py (tag
distri_v129_100). No migration.

## 19.0.1.129.101

«Nueva venta» redesign, phase 1 (owner, 02/12: «que funcione como el  
formulario del sistema»; S00683: $ 380.700 in cash approved on 01/12 with  
no record until the next day). Behind the flags already on (nueva_venta,  
ui_v2, venta_flexible). No migration (one new group, implied).  
(1) The header of a sale, one builder for every screen that shows a saved  
sale (controllers/barra_venta.py `barra_de_venta`, template `ficha_barra`;  
`barra()` of controllers/editar_venta.py now calls it): /pedidos/<id>,  
/facturas/<id>, /nueva-venta/hecho/<id>, the PC summary of «Nueva venta»  
(planilla.js `pintarBarra`) and /deposito/entrega/<id>. Buttons at the top  
left, in this order: «Nueva», «Confirmar», «Cobrar», «Imprimir», «Editar»  
(it was «Volver a borrador»), «Cancelar» (it was «Cancelar venta»). Status  
bar at the top right: Presupuesto → Orden de venta (it was Borrador /  
Confirmada), plus the chips Armado, Entrega, Comprobante (a link to the  
voucher) and Pago of a confirmed sale. A button the role never has is not  
drawn; one the state forbids is drawn disabled with a one-line reason  
underneath, taken from the mechanism it would call  
(`_distri_kit_bloqueo_aprobar`, `_distri_counter_sale_bloqueo`,  
`_distri_check_depot_delivery`, `_distri_editar_motivos`,  
`_distri_anular_plan` refusals). Each button is the entry of the existing  
mechanism, which checks again: «Confirmar» posts /pedidos/<id>/aprobar  
(with the WhatsApp question, the small form of the order screen,  
#fi-aprobar); «Editar» /pedidos/<id>/editar; «Cancelar»  
/pedidos/<id>/anular. With the header, the «Aprobar» card, «Remito PDF»,  
«Cobrar» and «Entregar en depósito» of the order's action list, its state  
chips and the bottom buttons of the done page are gone from their old  
places. dn.js: `form[data-dn-confirm]` asks before posting.  
(2) «Cobrar» on an order already confirmed and not packed (owner decision  
1): `action_distri_counter_sale` (models/deposito.py) accepts `sale` +  
`pendiente` besides a quotation: it skips the confirmation, packs it  
complete with the packer's own steps, validates the remito, posts the  
voucher and opens the depot delivery with the payment; its note says  
«desde una orden ya confirmada». New POST /pedidos/<id>/cobrar  
(administración, gerencia), then /deposito/entrega/<id>?mostrador=1&nv=1.  
`_distri_counter_sale_bloqueo` says why not: somebody is packing it («Lo  
está armando X»), paused, on a route, already delivered, generic customer,  
no products, or invoiced without packing. /deposito/mostrador lists those  
orders too, and the backend button shows on them.  
(3) «Imprimir» by state: GET /pedidos/<id>/imprimir/<doc> with  
presupuesto (a quotation) or pedido (a confirmed order), both Odoo's  
`sale.action_report_saleorder`; remito (`report_remito_pedido`, with  
`_distri_check_remito_access`: 403 otherwise); comprobante (the posted  
voucher the user may read, `account.account_invoices`, straight as a PDF:  
owner decision 9). 404 for an order the user cannot read or reach or a  
document the state does not have. One document is a link, two a small menu.  
(4) New group «Ventas: ver todas» (`grupo_ventas_todas`), implied by  
Administración (so by Gerencia): «Mis ventas» shows every sale and the  
«Vendedor» select to its members (models/mis_ventas.py `ve_todas`, it was  
Gerencia only). Sellers still see only their own. No user is named.  
(5) Caja closing warning (models/pendientes_mostrador.py  
`sale.order._distri_pendientes_mostrador`): /caja/cierre lists, above the  
count, the counter sales nobody finished, company-wide: confirmed and not  
packed for more than 2 hours; packed and waiting at the depot («retira»  
only when confirmed before today); delivered at the depot today with «No  
pagó nada» and still owing. Never a customer's web order  
(`distri_wa_state` direct), a parcel, «Ya entregado» or an order on a  
route. The cashier ticks «Ya lo vi» (the page asks only for the tick);  
`close_session(pendientes_vistos=…)` writes them in the caja's chatter with  
whether it was ticked. It never blocks the closing and reads nothing of  
what the caja expects, counts or its difference.  
(A) Depot / counter delivery (owner, 02/12: «tiene que ser rápido»):  
/deposito/entrega, the PC «Entrega y cobro» and the backend wizard no  
longer ask for the receipt code nor «¿Devolvió algo?». The wizard lost  
`code_option`, `code`, `counter_present` and `has_code`; the visit is  
always `delivered_no_code` with `no_code_reason` «Entrega en depósito (no  
se pide el código)» or «Venta en mostrador (cliente presente)», and  
`returns_answer` «none» (valid values every report already reads). What an  
old cached page still posts for them is ignored and no code try is  
counted. What the customer does not take is fixed by editing the sale.  
`return_ids` / `returns_received` stay on the wizard for callers in code;  
no screen fills them. The driver's app (/reparto) keeps both questions.  
(B) Customer search of «Nueva venta», phone and PC: every suggestion shows  
the address, street and localidad (/pedido/clientes `direccion`).  
(C) Loading an AgilPedido order: the second line of a customer suggestion  
is «localidad · dirección» (it was localidad, phone and price list;  
controllers/agilpedido.py `_cliente_detalle`).  
Not in this version (later phases): server drafts and autosave, editing  
before the voucher, the shop picker, the dense list, the header inside  
«Nueva venta». Tests: tests/test_v129_101_nueva_venta_barra.py (tag  
distri_v129_101).

## 19.0.1.129.102

«Nueva venta» redesign, phase 2 (owner: «el sistema es muy distinto del  
flujo de Odoo y confunde al operador»: it has to work like Odoo's sale  
form). Behind the flags already on (nueva_venta, ui_v2, venta_flexible).  
Migration: new columns only (no data rewrite); every existing quotation  
stays a «Presupuesto».  
(1) Drafts on the server, saved as they are typed (models/  
borrador_venta.py, controllers/borrador_venta.py, static/src/nueva_venta/  
borrador_venta.js). The sale in progress is a real quotation with  
`sale.order.distri_borrador`: created with the customer and the first  
product, then every change of the phone (/nueva-venta) or the PC planilla  
is saved on it a moment later (POST /nueva-venta/borrador, one request at  
a time; the draft bar says «Guardando…», «Borrador S00731 · Guardado  
10:14» or «Sin conexión: se guarda cuando vuelva»; what is pending goes  
with a beacon when the page is left). «Nueva» leaves it as «Borrador» and  
opens an empty sale; any number may be open. «Borradores (n)» in the bar  
and the «Borradores» tab of «Mis ventas» list them (/nueva-venta/  
borradores: mine; administración and gerencia everybody's; oldest first)  
and «Seguir» (/nueva-venta?borrador=<id>) takes one up again on either  
device, as it was. `distri_borrador_version` grows with every save: a  
screen that saves over a newer version gets 409 and is told to reload.  
localStorage stays as the copy of the sale open on that device and the  
buffer of what could not be sent; a cart kept there before this version  
becomes a draft once, when the screen opens («Descartar» of the old banner  
is now «Empezar otra» and loses nothing). A draft is kept until somebody  
discards it («Descartar borrador»: cancelled with the flag still on, so it  
is not a cancelled sale either); nothing discards it automatically.  
Borrador ≠ Presupuesto (both `draft` in Odoo; the flag tells them apart).  
A draft is in no queue of real orders: /armado and its badge  
(`_distri_armable`), «Pedidos para revisar» and its badge  
(`_distri_revisar_dominio`, the fields `distri_revisar_en_lista` /  
`_hoy`), /deposito/mostrador, the caja warning, «Mis ventas» (every tab  
but its own) and its totals, the customer's screen, «Repetir», the  
seller's portfolio (`_distri_chosen_customers`), «Listas y accesos»  
(`_pedidos_abiertos`), «Pedidos por vendedor». It has no receipt code, no  
WhatsApp state, no `distri_original`, and the «Pedido para revisar (rojo)»  
alert waits until it is an order. It is not confirmed nor sold at the  
counter from outside «Nueva venta» (`_distri_kit_bloqueo_aprobar`,  
`_distri_counter_sale_bloqueo`). «Presupuesto» is exactly as before.  
The four exits go on with the SAME record (same id, same S number):  
/nueva-venta/crear receives `borrador_id`; «A armar» and «Presupuesto»  
write /pedido's own order values on it (controllers/main.py `enviar`,  
CTX_BORRADOR, set server side only), «Mostrador» and «Ya entregado» turn  
it into the backend quotation they used to create  
(`_distri_borrador_a_presupuesto`); the flag goes off and the result is  
the order each exit made before. A second post of the same form  
(`envio`, kept in `distri_borrador_envio`) answers where the first one  
went; without `borrador_id` (an old cached page), with a discarded draft  
or with one another screen already turned into an order, the sale is  
created as before: what was typed is never lost behind another order. Safety net: an order confirmed or sent by  
any other path loses the flag (`write`).  
The header of a draft (/pedidos/<id>): status bar Borrador → Presupuesto →  
Orden de venta; «Editar» takes it up again in «Nueva venta», «Imprimir»,  
«Cancelar» discards it.  
(2) «Editar» before the voucher (models/editar_previa.py  
`sale.order.distri_editar_previa`; the same screen /pedidos/<id>/editar,  
without the day and «Cobrado»): add a product (in its unit of sale, at the  
list's price), take one out, change a quantity, a price, the point of  
sale, on a quotation and on a confirmed order nobody packed. A confirmed  
line is never unlinked (it stays at 0) and the pending remito follows the  
order. Administración (gerencia): any such order, prices included (the  
permission «Nueva venta» already had, `puede_cambiar_precios`:  
administración and Sistemas). A seller: only his own order (salesperson,  
«Mi vendedor es» or who loaded it), never a price (the inputs are read  
only and the server refuses). Refused while the packer has it, with the  
header's own reason («Lo está armando X…»); after the packing the sale has  
its voucher and the editor of 129.68 applies, untouched. Every edit leaves  
one message on the order nobody changes or deletes  
(`distri_venta_editada`): who, when, one line per change («Coca: 10 × $  
100 → 7 × $ 110», «se sacó», «no estaba → …»), the total, the point of  
sale and the reason. The header's «Editar» is enabled in those states  
(it read «Se edita cuando tenga su comprobante»).  
(3) The customer card and «Punto de venta / Entregar en», as Odoo's  
delivery address under the customer (models/punto_venta.py): once a  
customer is picked on the phone, the PC and when loading an AgilPedido  
order, a compact card shows his address, phone / WhatsApp (with its link),  
his balance and the select of his shops (the contacts of type delivery /  
other under him, 129.97), in step 1, no longer in the last step. Two or  
more shops: nothing is preselected and one HAS to be chosen (the screen  
and the server refuse every exit without it: «Elegí el punto de venta»);  
one shop: preselected (his own address stays an option when it has a  
street); none: the customer himself. The choice is `partner_shipping_id`.  
The same rule when a customer is assigned to an order that came without  
one (/revisar/<id>/asignar and its backend wizard: `entrega_id`) and when  
an AgilPedido order is loaded (`distri.importar.pedido.entrega_id`,  
/agilpedido/cargar/<id>/datos). The customer search of «Nueva venta»  
(/pedido/clientes?locales=1) also matches the name and the address of a  
shop and answers «CUSTOMER · Shop» with that shop preselected. Behaviour  
change against 129.97: no silent default to the customer's own address.  
(4) A paid sale edited down (owner decision; models/  
devolucion_diferencia.py): when what was collected for a sale is above its  
voucher and still open as the customer's credit, the order screen shows it  
and offers two buttons to the editors («Ventas: edición total») until one  
is pressed; an edit that leaves such a difference lands on that screen.  
«Devolver $ X en efectivo»: a caja outflow «Devolución a cliente» (new  
movement kind `devolucion`, with the customer and the order) in the open  
caja of the cashier who presses it, whatever happened to the caja of the  
original payment; it is a customer refund payment of the caja's cash  
journal applied to that credit, so his balance is right at once, and the  
closing reconciles it like a collection. «Dejar a favor del cliente»:  
nothing moves, the decision is written on the order and the customer  
(`distri_a_favor_decidido`). Never silently. Money the editor already put  
on another voucher of the customer is not offered back.  
(5) PC planilla: the customer's debt alert and balance chip are read again  
after «Entregar y cobrar» and after «Cobrar» (GET /nueva-venta/cliente/  
<id>/saldo; BUG-3 of the 129.101 E2E: it kept the debt read when the  
customer was picked).  
(6) Caja closing warning: a sale «armada, sin entregar (ya cobrada)» has  
the button «Entregar» (it read «Cobrar»). A repeated «Cobrar» on a sale  
already packed or delivered says so (it read «El pedido ya se tomó para  
armar»).  
Intentional differences with Odoo, kept: two or more shops force the  
choice (Odoo preselects the first delivery contact); a seller edits only  
his own order and never a price, nobody while it is being packed (Odoo:  
any salesperson until «Bloquear»); a draft is discarded, not deleted (its  
S number is used, as an abandoned quotation's in Odoo).  
Not in this version: the dense «Ventas» list (129.103), the header's  
«Confirmar» / «Cobrar» replacing step 3 «¿Cómo sigue?» (129.104), changing  
the customer before the voucher. Tests: tests/test_v129_102_borradores.py,  
tests/test_v129_102_editar.py (tag distri_v129_102);  
tests/test_v129_97_multilocal.py and tests/test_v129_101_nueva_venta_  
barra.py follow the two behaviour changes («Editar» before the voucher,  
no silent default shop).

## 19.0.1.129.103

Driver app, «Reparto v2»: a visit already saved that is opened and saved  
again (route 193, Simón, 01/12/2026: S00672 lost $ 43.600 of cash and  
S00638 lost a credited transfer of $ 35.700, charged to the driver; both  
fixed by hand in the data on 02/12). No migration, no new field.  
Cause: the phone computes «Le toca pagar» as the stop's `v2_due` minus the  
returns and credit notes of the visit on screen (app5.js `dueOf`), and  
`v2_due` was the order's residual of now even for a stop already visited.  
After the first save that residual already had the visit's own return  
(«Devolución informada», `_distri_saldo_facturado`), its cash «a rendir»  
and its credited receipt off. The phone keeps the first `v2_due` until it  
downloads the route again, which a reopening always does: from then on the  
return counted twice and the visit's own payments were taken off what it  
had to collect, so the screen showed too little or $ 0, the amounts that  
follow «Le toca pagar» were rewritten (the transfer of a «Mixto» to $ 0)  
and the driver saved «No pagó» or cash alone.  
(1) models/reparto_v2.py: a visited stop carries what was due before the  
visit (`_distri_v2_due_before_visit`: the snapshot `v2_due_at_download`,  
never above the order; without a snapshot, the order), the base  
`_distri_v2_due` already used for the charges. A pending stop is as  
before; `payments_due` stays the residual of now (it only informs). An  
older cached app5.js is fixed by this alone.  
(2) static/src/reparto/app5.js: on a visit already saved with cash or a  
transfer, adding or removing a return or a credit note no longer rewrites  
the cash and the transfer (`autoOn`); they change when the driver types or  
taps a way of paying, and a line says when they are above what is due.  
The card says «Le toca pagar» (not «Ya está pagado $ 0») when the order is  
paid by this very visit. Saving a visit that had a transfer without it  
says so in the confirmation («OJO: esta visita tenía una transferencia de  
$ X con comprobante y ahora queda SIN transferencia»). A visit never  
saved works as before.  
Not changed (owner's rule): the server still writes the visit the phone  
sends: a transfer the driver takes out on purpose is taken out, also one  
whose receipt was already credited (pending owner decision: refuse it).  
Tests: tests/test_v129_103_visitas_reabiertas.py and  
tests/data/reparto_v129_103.js (tag distri_v129_103).

## 19.0.1.129.105

«Ubicaciones» and «Cómo llegar» (owner's decisions of 03/12/2026, mockups
FtctT3VHkR9L3hgxw1Zcjr, pre-build review revision-fable-2026-12-03).  
(1) models/ubicacion.py: new model `distri.ubicacion` («Ubicaciones de  
clientes», Reparto menu, administración): one row per customer or delivery  
address with the point, `confianza` (alta / media / baja / a_elegir), the  
derived `estado` (Confirmada / A confirmar / Dudosa / Sin ubicación),  
`fuente`, last update and who; history in its chatter. The contact's own  
`partner_latitude` / `partner_longitude` are no longer written by any screen  
(a point already there is read as confirmed until the contact gets an  
«Ubicación» of its own; the contact form can only clear it).  
(2) One resolver, `res.partner._distri_location()`, used by the driver app  
payload (stop `location`: estado, nav, map, search; `customer.lat/lng`),  
the «Llegué» distance flag, the customer card of «Contactos» (fichas) and  
«Nueva venta» (phone and PC, by point of sale), the contact form and its  
«Sin GPS» filter. Links: «Cómo llegar» =  
`google.com/maps/dir/?api=1&destination=lat,lng&travelmode=driving&dir_action=navigate`,  
«Ver en el mapa» = `google.com/maps/search/?api=1&query=lat,lng`; without a  
point, the address text in Google Maps search. A child contact that is not a  
shop of its own uses the location of the customer above it.  
(3) Writers: the driver's «Confirmar ubicación» / «Usar dónde estoy» and the  
office's «Guardar como ubicación del cliente» and contact form = confirmed  
(alta); the seller's GPS in «Nueva venta» and the customer's pin from the  
order link = «A confirmar» (media), only when there is no better location.  
(4) Auto-confirmation, server side only (models/reparto_gps.py  
`_distri_auto_confirm`): a delivered visit whose «Llegué» and close are both  
good fixes (accuracy known and ±30 m or better, not «precisión baja») and  
within 50 m of each other confirms the location at the arrival point. A  
confirmed location is never moved by a visit.  
(5) «Lejos del cliente» is only flagged against a confirmed location; an  
approximate one keeps the distance but never sets `far`.  
(6) Driver app (app3.js, app5.js, app.css): the visits list has no stop  
numbers (owner: «porque confunde»; the header keeps «3 de 12») nor in  
«Orden de las visitas»; each row is a `<div>` holding the visit link and a  
48px «Cómo llegar» button coloured by state (green Confirmada, orange A  
confirmar with «≈», grey Dudosa, grey dashed and disabled Sin ubicación),  
with a legend; a long press on the button never starts the drag. Inside the  
stop (Llegué, the visit of v1 and v2): the band «Ubicación confirmada» /  
«Ubicación aproximada» (amber: «Marcá «Llegué» en la puerta y cerrá la visita  
al irte: así queda confirmada») / «Ubicación dudosa» / «Sin ubicación  
guardada · buscá por la dirección», with «Cómo llegar» or «Buscar la  
dirección en Maps». Tapping a link sends nothing. «Ubicación y horarios»  
opens the pin with the maps/search link.  
(7) Driver app robustness for the trips to Google Maps (review items 1–2):  
the visit being typed is kept per stop in `S.local.drafts` (IndexedDB, with  
its visit_uuid and photo) shortly after each change and when the app goes to  
the background, taken up again by the visit screen («Recuperamos lo que  
estabas cargando») and dropped when the visit is saved (12 h at most); the  
last screen and scroll are kept in localStorage and an app opened again  
from the icon (start_url /reparto, no hash) goes back to them (4 h at most).  
(8) Import: `distri.ubicacion._distri_import_rows` and  
scripts/ubicaciones/importar_clientes.py (odoo shell) load the location map  
(mapa-clientes-2026-12-02/clientes.json: id, lat, lng, confianza, fuente  
only); idempotent, never replaces a location confirmed in the system; a row  
without a point is «a elegir». Run in práctica only.  
No migration: the new table starts empty. Tests:  
tests/test_v129_105_ubicaciones.py and tests/data/reparto_v129_105.js (tag  
distri_v129_105); tests/test_reparto_gps.py, test_datos_entrega.py,  
test_v129_41_contactos.py and test_v129_35_venta.py follow the writers  
moving to «Ubicaciones».

## 19.0.1.129.106

Planned and built as 19.0.1.129.104; released as 129.106 after 129.105.  

Three owner decisions of 03/12/2026 on what 129.101 / 129.102 built.  
Migration: one new column (`sale.order.distri_presupuesto_nv`), no data  
rewrite: on 03/12 production had no open «Presupuesto» of «Nueva venta».  
(1) A «Presupuesto» of «Nueva venta» is out of Armado until it is  
confirmed. The exit «Presupuesto» (also when the sale was typed on a  
draft) marks the quotation `distri_presupuesto_nv` (controllers/  
nueva_venta.py); while it is a quotation it is not `_distri_armable`  
(models/armado.py): not in /armado «Para armar», its chips, the order's  
screen for the packer (404), «Tomar pedido», nor the tablero / menu badge  
(controllers/armado.py `_pedidos_del_dia`, controllers/tablero.py  
`_badge_armado`). Confirmed («Confirmar» / «Aprobar» of the header, the  
backend, «Cobrar»), it is an order like any other. The confirmation page  
says «No entra a Armado hasta que se confirme». Unchanged: «A armar»  
(confirmed at once), the quotations of /pedido and «Tomar un pedido» not  
approved yet (decision 7), the anonymous ones (held until released),  
AgilPedido, every confirmed order; the other queues still list the  
«Presupuesto» («Pedidos para revisar», «Mis ventas», the counter list).  
(2) «Devolver $ X en efectivo» (129.102) only out of today's caja  
(models/devolucion_diferencia.py): the cashier's open session whose day  
is today. Without one: «Abrí la caja de hoy para devolver en efectivo.  
También podés dejarlo a favor.»; with a caja of another day left open:  
«Tu caja abierta es la del dd/mm. Cerrala y abrí la caja de hoy…».  
Nothing is written and «Dejar a favor del cliente» stays on the screen.  
Unchanged (owner): what the editor already put on the customer's other  
vouchers is not offered back; a one-shop customer defaults to that shop.  
(3) The caja total «Gastos y proveedores» reads «Salidas de caja» (it has  
the refunds to customers since 129.102): /caja on the phone and the PC,  
the closing summary (views/caja.xml) and the backend field label  
(`distri.caja.total_salidas`, name kept). The printed closing (the bill  
count) has no such line. Not changed: the list of movements of a closed  
caja already had a group «Salidas de caja» (controllers/caja.py), which  
also lists the withdrawals and bank deposits that the totals show apart  
as «Retiros y banco».  
Tests: tests/test_v129_106_decisiones.py (tag distri_v129_106);  
tests/test_v129_102_borradores.py follows (1).

## 19.0.1.129.108

19.0.1.129.108 (review findings H-19, H-20, H-31):  
(1) One rule for typed amounts (H-19). «25,000» was $ 25.000 in the driver  
app and $ 25 on /cobro, /deposito and the caja. models/montos.py  
(`parse_monto`) is the only server parser and static/src/kit/montos.js  
(window.DNMonto) its JavaScript twin, same rule and same test table: «.»  
groups thousands, «,» marks cents; «25.000» = 25000, «25.000,50» and  
«25000,5» = 25000,5, «1500.5» (keypad) = 1500,5; a comma followed by  
exactly three digits («25,000», «1,500») is AMBIGUOUS and never guessed:  
the screens ask «¿Quisiste decir $ 25.000 o $ 25?» (kit sheet, or a plain  
dialog on /cobro and the driver app) and write the answer back  
unambiguously; the server refuses it with the same question  
(distri.cash.collection._cash_amount, used by /cobro, cobrar, the caja,  
/deposito, the receipt uploads; models/nueva_venta.py precio_valido), so an  
old cached page cannot slip it through. «1.5» / «12.50» stay refused  
(C12). Replaced copies: caja.js, deposito.js, planilla.js, comprobantes.js,  
nueva_venta.js (prices), reparto/app3.js parseMoney (app5 NC amount asks  
too; returns quantities keep the loose reading). montos.js is loaded by  
dn_head (every kit page), /cobro and the driver app (cached by its service  
worker). Not changed on purpose: editar_venta (inputs type=number, the  
browser sends «1500.5»), listas.py CSV prices, MP/OCR/AgilPedido text  
parsers (not typed by people on these screens).  
(2) A truthful «not saved» in «Nueva venta» (H-20). sale.order  
`distri_idem_clave` (indexed, unique): the sale's own token (`envio`, one  
per sale on the device, kept until «Nueva venta») and the exit, hashed  
with the user id (the same token as another exit is another sale, as 129.30).  
/nueva-venta/crear returns the sale already made with that key (even  
with the cart touched); a parallel post of the same key rolls back with  
«ya se está cargando». On a timeout or network error the PC and the phone  
say «No sabemos si se guardó. Verificando…» and ask GET  
/nueva-venta/verificar?envio=… (same gate as the screen; only the same  
user finds it): saved = it goes on with that sale; not saved = «Cargar la  
venta» again sends the same key, never a duplicate. No migration (new  
empty column).  
(3) Safe deploy (H-31, scripts only): scripts/actualizar-modulo.sh refuses  
to deploy code without a passing stamp of the new scripts/probar-commit.sh  
(whole suite on a throwaway Postgres and data volume, golden copy of the  
practice environment, never production; stamp keyed by the tree of  
addons/), unless --sin-pruebas "<motivo>" (loud warning, logged); takes  
scripts/respaldo-antes.sh deploy-<version>-<snapshot> before stopping Odoo  
(aborts if it fails); checks /web/login = 200 and the installed version  
after the start and prints the rollback command and the backup on  
failure; --dry-run prints every step; logs/despliegues.log.  
Tests: tests/test_v129_108_montos.py, tests/test_v129_108_idempotencia.py  
(tag distri_v129_108), tests/js/test_montos.js (node).

## 19.0.1.129.109

19.0.1.129.109 (user report: an older sale could not be found nor  
annulled):  
(1) «Mis ventas» (models/mis_ventas.py, views/mis_ventas_app.xml,  
static/src/mis_ventas/): new periods «Mes pasado» (the whole previous  
calendar month, Argentine time) and «Todo» (no date limit); «Hoy», «Esta  
semana», «Este mes» and the default «Esta semana» unchanged. A search  
(`q`) ignores the period: it looks in every date, still within the status  
tab, the seller scoping (`de_vendedor`; «Ventas: ver todas» and the  
«Vendedor» select) and LIMIT (300); the page says «Buscando «…» en todas  
las fechas» with «Quitar la búsqueda», no period tab is lit while  
searching and picking one ends the search. Typing still filters the loaded  
cards at once (now on the same fields as the server: number, customer,  
web name, shop, reference); Enter sends a changed search to the server  
(«Tocá Enter (Buscar) para buscar en todas las fechas» until then). The  
totals are those of the listed orders (the 300 note says so).  
(2) Customer sheet /clientes/<id> (controllers/fichas.py): «Ver todas sus  
ventas (N)» (?todas=1) lists up to 500 orders, same access as the last 10;  
«Ver solo las últimas» goes back. So «Anular venta» on an older order's  
sheet is reachable from the customer too.  
(3) «Pedidos para revisar» (owner-approved): the queue kept only today's  
and yesterday's orders plus the held ones, so a Saturday order without  
customer or confirmation was gone on Monday. `_distri_revisar_dominio`  
(and the compute of `distri_revisar_en_lista`) now also keeps every order  
still not confirmed (state draft/sent: the red and yellow of «Por  
confirmar»), of any date, never a «Nueva venta» draft nor a cancelled  
one; it leaves when confirmed (green, gone after yesterday) or cancelled.  
No date bound: the sales of this system start on 19/11/2026 (the old  
history is distri.cuenta.movimiento, not sale.order); in práctica the new  
rule adds 0 orders today (9 unconfirmed, all already listed). The /tablero  
badge and banner use the same domain. A card older than yesterday still  
waiting shows «hace N días»; the sort (red, yellow, green; newest first)  
is unchanged, so the waiting ones stay before the confirmed under LIMIT.  
Audit of the other kit lists with a date or recent window: not changed in  
this version, reported to the owner (/rendiciones «Rendidas» 7 days; /caja  
Online cash 7 days; /comprobantes/mios 30 days; the customer sheet's open  
invoices 20).  
Tests: tests/test_v129_109_filtros_fecha.py (tag distri_v129_109);  
tests/test_v129_18_mis_ventas.py follows (1), tests/test_revisar.py (3).

## 19.0.1.129.110

19.0.1.129.110 (review findings H-45, H-46; plan stage 5.1 and 5.2, layout  
only: no data, route or JavaScript change):  
(1) Design variables (5.1). `--dn-surface`, `--dn-err`, `--dn-err-ink`,  
`--dn-ok-ink` and `--dn-warn-ink` were used by nueva_venta.css and  
planilla.css and defined nowhere (their fallbacks were a fourth red, green  
and amber). kit/dn.css now defines them as aliases of `--dn-card`,  
`--dn-red`, `--dn-red-text`, `--dn-green-text` and `--dn-amber-text`, so  
«Nueva venta» and the PC sheet take the kit's colours (green text  
#1b6e3c → #00675a, amber #8a5a00 → #6b5200, red #c92a2a → #b42318).  
`--dn-scale` (ajustes.css) gets its default 1; the legacy `--red-border`  
is `var(--dn-red-line)` (same #eeb2aa). Not touched: distri_ui.css's own  
legacy palette (driver app, /cobro without ui_v2, login; `--green-border`  
of login.xml keeps its fallback).  
(2) Wide office screens (5.2). New kit layout: `<body class="dn-wide">`;  
from 1024 px the column, the top bar and the form bar use `--dn-page-w`  
= 1440 px (760 px before; below 1024 px nothing changes). `.dn-cols`: the  
cards of a page side by side (columns of at least 420 px; every other  
child spans the row). `.dn-tablewrap`: a wide table scrolls inside its box  
and its header row stays visible. deposito.css and revisar.css read the  
same token for their top bars.  
Applied to: «Mis comprobantes»; every «Listas y accesos» page (the  
customers in columns, the cigarette grid and the upload preview in  
.dn-tablewrap); «Tablero de  
verificación», its queues and «Comprobantes subidos» (cards in columns);  
«Pedidos para revisar» (cards in columns); the customer sheet  
/clientes/<id> (its invoice and order rows in columns); the Depósito hub  
(the actions and the rows in columns) and «Mis comprobantes a reclamar»  
(cards in columns).  
Kept at 760 px on purpose (single-column forms, a two-column redesign is  
not a mechanical change): «Subir comprobante» and the receipt pages, the  
order and invoice sheets (/pedidos/<id>, /facturas/<id>: confirm with  
WhatsApp, differences, payments are forms), «Anular venta», «Volver a  
borrador», «Entrega en depósito», «Venta en mostrador», «Cierre de caja  
depósito». /rutas was already 1600 px wide.  
Tests: tests/test_v129_110_diseno_ancho.py (tag distri_v129_110).

## 19.0.1.129.111

19.0.1.129.111 (owner, 04/12: «Caja gerencia»). The manager's cash is the  
business's FINAL cash, never handed to anyone; until now he was one more  
cashier: his cash waited in «Recibos pendientes» (1.1.1.02.003) for a  
daily caja he never opened («No tenés la caja abierta…») and his own depot  
boxes waited for a cashier. models/caja_gerencia.py:  
(1) New group «Caja gerencia: efectivo final» (own privilege «Caja  
gerencia»); migrations/19.0.1.129.111 puts the user «gonzalo» in it  
(archived too) and sets distri_pedido.caja_gerencia_desde = the upgrade  
day. With nobody in the group for a company nothing changes there.  
(2) Ledger: cash journal «Caja gerencia» (CGER, account.journal  
distri_caja_gerencia; its default account, created by Odoo under the cash  
group, is the final cash balance) and the reconcilable transit account  
«Efectivo a entregar a gerencia» (distri_pedido.caja_cuenta_gerencia_transito,  
default 1.1.1.01.090), both created by the migration / the first time.  
Every entry is a CGER statement line, like the daily closing.  
(3) His collections (Cobrar / Registrar pago cash in CSH1, the 118 rule;  
/cobro and depot deliveries in his own «Caja depósito») go straight into  
Caja gerencia: a CGER line reconciles the payment's «Recibos pendientes»  
line (customer receivable untouched). No daily caja takes them, no  
warning (the Cobrar wizard says «Este efectivo entra directo en la Caja  
gerencia»), other cashiers no longer see nor receive his boxes; his boxes  
of past days close by themselves once all their cash entered. Hooks never  
block a collection; the hourly cron «Caja gerencia: traer el efectivo de  
gerencia» retries. A payment reset/cancelled afterwards leaves Caja gerencia.  
Only payments/boxes dated from caja_gerencia_desde: the older ones are moved  
once by scripts/caja-gerencia-migrar.py (odoo shell; DRY-RUN by default,  
COMMIT=1 applies; checks no customer balance change, «Recibos pendientes»  
down and Caja gerencia up by exactly the moved amount, idempotent).  
(4) Every other cashier's closing books «se retira» to the transit account  
instead of «Cta particular socio» and the caja is «Sin recibir por  
gerencia». «Recibir en gerencia» (only the group; /caja/cerradas/<id> and  
the backend form) books transit -> Caja gerencia reconciled with the  
closing's line and records who/when (distri.caja gerencia_state,  
gerencia_received_by_id, gerencia_received_at, gerencia_line_id). Undo  
only by the group with a reason (chatter; backend wizard or the page). A  
received caja cannot be reopened until undone; reopening a pending one  
drops the mark and the next closing sets it again. A gerencia user's own  
daily caja (if he opens one) is received by himself at its closing.  
Closings before this version are not marked (their «se retira» stayed in  
«Cta particular socio»).  
(5) Screens: «Historial de cajas» tab «Sin recibir por gerencia», chips and  
the line «Caja gerencia $ X · sin recibir por gerencia: N cajas, $ Y»  
(template inheritance, views/caja_gerencia.xml); backend menus «Caja >  
Sin recibir por gerencia» and «Movimientos de la Caja gerencia», list  
column/filters and form buttons.  
Outflows of Caja gerencia (suppliers, expenses, withdrawals) are not built:  
they will be CGER statement lines (`distri.caja.gerencia._book`).  
(6) Owner, 04/12: the «se retira» of every closing before this version  
went to the manager as well. scripts/caja-gerencia-migrar.py step 2  
(`distri.caja.gerencia._historical_closings` / `_receive_historical`)  
finds those closings by origin (the closing statement's own line «Se  
retira al cerrar la caja»: linked to no movement, amount = -withdrawn, on  
«Cta particular socio»; not by label, the practice copy rewrites labels),  
books one CGER statement line per closing dated the closing day  
(Caja gerencia against Cta particular socio) and marks the caja received by  
the manager at its closing moment, `gerencia_note` «recepción histórica,  
migración 129.111» (shown on the page and the form; not undone from the  
screens). «Retiro del dueño» outflows and manual entries on that account  
stay and are listed by the dry-run. Checks: no customer balance change,  
Cta particular socio down and Caja gerencia up by exactly the reclassified  
total, idempotent.  
Tests: tests/test_v129_111_caja_gerencia.py (tag distri_v129_111).

## 19.0.1.129.112

Built on 13/12 (branch fix/v129-112-cuenta-propia-cvu, manifest left at  
129.111) and never released alone; released inside 19.0.1.129.116.  
A CVU/CBU read on a receipt decides alone whether it is the company's own  
account. The owner's CUIT and name also hold his personal bank accounts, so  
a $609.000 transfer to his BPN CBU passed as paid to the company on  
03/12/2026. `WhatsappMessageComprobante._distri_other_account`: when the  
receipt shows a destination account (CVU/CBU or alias) only that account  
counts (`_own_destination` in models/cobros.py: the same alias, or a  
22-digit number whose last 16 digits are an own one's or one digit away,  
an OCR slip); the CUIT and the holder's name count only when no account  
was read. Tests: tests/test_cobros.py (tag distri_cobros).

## Unreleased

**«Reposición de empleado» in the Caja del día** (owner-approved).  
Until now the cashier could only take back an employee's debt with «Lo  
trajo», and only for a whole «Lo trae mañana» shortage; anything else was  
an «ajuste» typed by hand. New button «Reposición de empleado» on /caja  
(with distri_pedido.caja_v2 on, like «Adelanto para la ruta»):  
/caja/reposicion lists the employees (internal drivers and cashiers, and  
anyone who owes in «Deudas de empleados» or «Deudores varios») with what  
each one owes and his open charges; the cashier picks one, types the amount  
and an optional note. `distri.caja.add_employee_repayment`  
(models/caja_reposicion.py) makes exactly the hand-made movement: an  
«ajuste», positive, `who` = the employee, `debt_partner_id` = his res.users  
partner, no case; the closing books it against «Deudores varios» of that  
partner. An amount equal to one open charge (case «cash»/«expense» booked as  
his debt, open, not replenished) takes that case and marks it «Repuesto», so  
«Deudas de empleados» shows it settled. The debt checked is the posted  
balance plus what the open cajas will book at their closing; more than that  
is refused (a surplus is not a debt cancellation). Only on the cashier's own  
open caja; the same «Guardar» twice is one movement (like «Salida de caja»).  
Tests: tests/test_caja_reposicion_empleado.py (tag distri_caja_reposicion).

**A route whose driver may self-dispatch leaves without the load control**
(owner-approved). When the route's driver may self-dispatch
(`can_self_dispatch`: Administración or Gerencia), the driver app skips
«Control de carga» and shows «Iniciar ruta» with «Salir a repartir» right
away (`skip_dispatch` in the route payload and the load poll; app3.js
`viewStart`). On «Salir a repartir» (reparto_sync `_apply_depart`, via
despacho.py `_skip_dispatch_before_depart`) every order not ticked yet is
marked loaded (after his own ticks, which keep their place, in route order)
and checked by the driver at that moment, the route is controlled by him,
and the route gets one note «Salida sin control de despacho (autodespacho de
<name>)». «Controlado» on /despacho fills the ticks the same way. Orders
«Queda en el depósito» stay as they are; a load fully ticked by hand gets no
note. /despacho keeps such routes on the board with the pill «SIN CONTROL:
AUTODESPACHO» and a banner on the route. Ordinary drivers keep the full
double control.  
Tests: tests/test_autodespacho_salida.py (tag distri_autodespacho).

## 19.0.1.129.113

19.0.1.129.113: «Planificación de rutas» (/rutas) on the PC shows every  
order of every route at once, without scrolling inside anything (owner,  
13/12; only the layout, no pre-assignment, no «Pausa»). Same template,  
same actions, same rules. From 1024 px (static/src/rutas/rutas.css) the  
board is full-width BANDS stacked one under another and the page scrolls:  
«Sin ruta · depósito» is the band on top (search and zone chips on its  
header line, its orders in a wrapping grid of ~230 px cards per zone), and  
every route is a band with one header line (title and state, driver,  
pedidos/bultos totals, prints, footer actions) over its stops as compact  
cards (visit number, amount and «Mover a…» on top, the customer in at most  
two lines, order · bultos · notice, the load/state chip) that flow left to  
right in visit order and wrap (minmax 170 px: ~10 per row on 1920 px, a  
30-stop route takes 3 rows). Notes of the route stay above the cards, «Quedan  
en el depósito», hints and «Zonas y asignación automática» below. Below  
1024 px (tablet and phone) the board is the vertical one, unchanged.  
rutas.js: in a wrapping grid the drop position walks the cards in visit  
order and compares the pointer with each card's middle in both axes (a card  
on a lower row, or on the pointer's row with its middle to the right, is the  
one it goes before), shown as a bar beside that card instead of a  
placeholder cell that would reflow the rows; the vertical list keeps the  
Y-only rule and its line. Dragging near the top or bottom of the window  
scrolls the page. A repaint (every action and the 15 s refresh) keeps the  
page's scroll position. Drag and drop across bands, the reorder inside a  
route and «Subir/Bajar una parada» are unchanged.  
The page has no map panel; nothing to move there.

Same version, owner, 13/12, second batch:  
(1) **Alphabetical before the departure.** The board lists «Sin ruta ·  
depósito» (each zone; was oldest packed first) and every route still at  
the depot alphabetically by customer, case- and accent-insensitive with  
«ñ» after «n» (`despacho.alpha_key`); a customer's orders stay side by  
side. /despacho lists each zone the same way. The stored `sequence` is  
not touched; only the display. The reorder inside a route is gone from  
the board (no drag inside a band, no «Subir/Bajar una parada»; the  
`orden` action stays on the server); moving between routes is the same,  
and a drop only says which route.  
(2) **Reverse-load visit order, always.** «Salir a repartir» applies  
`_sequence_by_reverse_load` at every departure (reparto_sync  
`_apply_depart`), whatever the phone sends (55 of 62 drivers accepted it).  
app3.js step 2 «Orden de las visitas» no longer asks: it shows the order  
(last loaded on top; a tick still in the outbox after, as `loadRank` did)  
and one «Salir a repartir». The chatter note stays («Al salir …, las  
visitas quedaron al revés de la carga: …»). Training texts updated.  
(3) **«Ruta N».** New field `distri.route.day_number`, set once at  
creation: N follows the highest of the date, trips apart (an empty route  
deleted last frees its number). A new route's stored name is «Ruta N · dd/mm» (the date because  
the name is shown alone in Caja, Rendiciones and the backend lists); the  
board, /despacho, the driver app and the printed hoja de ruta / remitos  
say «Ruta N» (`_planning_title`, was «Ruta N · Viaje T»), the driver  
apart. Existing routes keep their stored name (no rename); their title  
is their position among the day's routes. `trip` stays (the «Nueva ruta»  
form, «Nuevo viaje 2 con …», the twin warning).  
(4) **Band order.** Routes still at the depot first, in «Ruta N» order;  
the ones that already left (and closed/settled) fold into «Rutas que ya  
salieron» at the bottom (its open state survives the 15 s refresh, and it  
does not pause it).  
(5) **Cards.** The stop cards and the depot cards show the whole address  
(street, street2, city), wrapping, never cut; the customer name is not  
clamped; stop cards are 190 px minimum. No visit number on any card (as  
19.0.1.129.105 did in the driver app); each band's header shows «N pedidos  
· M bultos» in bold, and so does the depot's.  
Tests updated: test_despacho (the reverse order without the flag),  
test_v110_planificacion (titles, the new route's name, the sheet, the  
remito, the «nueva» message), test_v113_reparto (the app's route title).

## 19.0.1.129.114

19.0.1.129.114: «Ruta sugerida», phase 1 (owner, 13/12; design:  
propuesta-rutas-2026-12-13, «Recorrido»). Depends on 129.113's  
reverse-load order at departure. Never imposed: the driver's MAIN screen  
stays his reorderable visits list (app5.js, long-press drag), unchanged.  
(1) **«Ruta sugerida» button.** A card on the visits list (and on  
«Control de carga» / «Iniciar ruta» before leaving), «Reparto v2» only,  
with 2+ pending visits. It opens #sugerida (new static/src/reparto/app6.js,  
loaded after app5.js and chained over its hooks): km and driving minutes,  
the return time with the service time, the suggested order (customer,  
address, approximate arrival, «Llega con el local cerrado (abre 18:00)»),  
«Usar este orden» (only after leaving: app5.js `commitOrder`, the same  
offline-safe path as the drag: kept on the phone, sent to  
/reparto/api/order when there is signal) with «Deshacer» (his previous  
order back; also on the list card), and «Volver a mi lista» (nothing  
changes). Online only: offline the card says «Necesita conexión».  
(2) **«Cargar en este orden».** The suggested order reversed, folded  
(open before leaving): a help for asking the orders at the depot. If he  
loads that way, the 129.113 rule leaves his list in the suggested order.  
The depot has no loading list.  
(3) **The calculation** (models/ruta_sugerida.py, POST  
/reparto/api/ruta_sugerida, read-only). The company's own OSRM  
(`distri_pedido.osrm_url`, default http://osrm:5000, timeout  
`distri_pedido.osrm_timeout_s` 3 s) gives the duration/distance matrix;  
the solver is osrm_recorrido.py's: nearest neighbour + 2-opt + or-opt with  
the full time evaluation, under 0,6 s. Start and end at the depot: the  
company contact's point if it has one, else `distri_pedido.ruta_deposito`  
(-38.9527702,-68.1199905; the system had no depot setting). Customer  
points from the one resolver (`_distri_location`, as «Cómo llegar»).  
Parcels go to the ETON terminal (`distri_pedido.ruta_terminal_eton`), all  
of a route's parcels one stop. Orders to the same point are one stop.  
Stops without a usable point go last, «Sin ubicación». Only pending stops  
(the phone sends its pending ones and the last it closed: its outbox may  
be ahead). Mid-route the tour starts at the route's newest GPS point of  
the last hour (one of the four moments of reparto_gps; nothing new is  
captured), else at the last visited stop.  
(4) **Siesta = preference.** `distri_delivery_hours`; arriving while  
closed costs `distri_pedido.ruta_siesta_penalidad_min` (15) minutes of  
driving; `distri_pedido.ruta_servicio_min` (9) per stop.  
(5) **OSRM down** (or slow): «No se pudo calcular la ruta sugerida  
ahora…»; the list never changes. OSRM networking: /srv/osrm/compose.yaml  
joins the Odoo docker networks as external networks (/srv/osrm/LEEME.md);  
nothing new published.  
(6) **Waze.** The resolver adds `waze_url`  
(https://waze.com/ul?ll=LAT,LNG&navigate=yes) and the driver app's  
location gets `waze`: «Waze» next to «Cómo llegar» inside the stop  
(app3.js `locationBand`). The suggested screen also offers «Ver las  
próximas paradas en Google Maps» (the next 4 as waypoints).  
No map in phase 1 (no map library in the app, no external tiles): a  
follow-up. New params in data/parametros.xml (noupdate). No migration.  
Tests: test_v129_114_ruta_sugerida (solver, siesta, ETON, missing points,  
OSRM down, origin, endpoint; OSRM mocked; the app in node,  
tests/data/ruta_sugerida_v129_114.js); test_v129_105_ubicaciones (the  
location payload's new `waze` key).

## 19.0.1.129.115

19.0.1.129.115: automatic pre-assignment of the Neuquén city routes  
(owner, 13–14/12; design: propuesta-rutas-2026-12-13/LEEME.md, replayed on  
16 days: 77 % agreement with the dispatcher, 5.2 route changes a day, no  
Fiorino trip over 84 bultos). Behind `distri_pedido.preasignacion` (OFF  
unless "1"; data/parametros.xml creates it at "0", so production does not  
change until it is turned on; práctica turns it on in flags.sql).  
(1) **The fall.** Every order of Neuquén city that finishes packing  
(`distri_armado` → «armado», any path) falls into one of two ZONE ROUTES of  
the day, created by the rule when needed (distri.route.distri_preassign_zone):  
«Zona A · oeste y norte» or «Zona B · centro y este», split by a line at  
155°, 1 km ESE of the depot, that moves inside ±3 km (every 250 m) to even  
the load = 0,7 × stops ÷ 25 + 0,3 × bultos ÷ ref (Fiorino 84, Jumper 120,  
soft). Hysteresis: the line moves only when the gap drops ≥ 0,08, and an  
order within 1 km of the line keeps its route. Each finished order  
recomputes with every pending order of the day (packed today, not fixed).  
The rule (models/preasignacion_regla.py) is the proposal's regla.js /  
05_recalculo.py, ported and checked event by event (0 differences on the  
03/12 day and on the synthetic day of the tests). It runs after the  
packer's transaction commits (postcommit, own cursor, one at a time), so  
packing never waits for it nor fails because of it. Every number is an  
ir.config_parameter `distri_pedido.preasignacion_*` (noupdate).  
(2) **Never moved:** what the dispatcher moved by hand on the board (also  
back to the depot: sale.order.distri_preassign_manual), what he fixed  
(«Dejar fijo en esta ruta» on the card, «Dejar fijos» on the route), an  
order ticked on the truck, a route that left or whose load was  
«Controlado», an order left at the depot from a route, an order that came  
back from a route.  
(3) **Trips.** Each zone route is one trip: when it left (or was  
controlled), the zone's next orders go to a NEW route of the zone (next  
trip, the previous trip's driver, changeable). The Fiorino  
(`distri_pedido.preasignacion_fiorino`: the logins that drive it, default  
«simon») never takes more than 84 bultos on a trip: the pending orders  
closest to the line go to the other zone. No driver preferences: zones are  
routes; the dispatcher assigns the drivers as before.  
(4) **Town routes** (owner, 14/12): Centenario falls into a «Centenario»  
route, Plottier and Senillosa together into one «Plottier – Senillosa»  
route (distri_preassign_zone `centenario` / `plottier_senillosa`). No line  
and no balance; by the order's zone (`_distri_route_zone`), no point  
needed. Only on the town's delivery day (distri.zona days, `reparte_el` with  
Argentina's weekday; Plottier – Senillosa when either delivers): on other  
days they wait in the depot. Not only orders packed today: one packed  
earlier in the week falls on the delivery day. Same mechanics as the zone  
routes (one route per group and trip, a new route for the next trip with  
the previous trip's driver, «auto», «Dejar fijo», «Pausa», never manual or  
returned orders); on the Fiorino an order over 84 starts the group's next  
trip, never a Neuquén zone. Neuquén orders are never added to a town route  
(the dispatcher drags the ones on the way, which pins them) and town  
routes never count for the zones' balance. On a delivery day the board  
also schedules a recompute when it sees town orders still in the depot  
(page load or its 15 s refresh), so earlier-packed ones fall without a new  
packed order; no cron (práctica keeps every cron off). This replaces the  
«Plottier – Senillosa» depot block of the first draft.  
**What waits in «Sin ruta · depósito»:** the parcel towns (Zapala, Cutral  
Có, Catriel…), Neuquén orders without a usable point (confirmed or to  
confirm) or packed on another day, town orders on a day their town does  
not deliver. Parcels go to the ETON terminal  
(`distri_pedido.ruta_terminal_eton`): that is their point, they ride a  
Neuquén zone route and all of a route's parcels are one stop.  
(5) **«Pausa» / «Reanudar»**, one global button at the top of the depot  
column (`distri_pedido.preasignacion_pausa`): paused, nothing is recomputed  
or moved and newly packed orders wait in the depot as before; «Reanudar»  
recomputes. Pre-assigned cards carry a dashed «auto» mark until fixed or  
moved; zone routes show their zone under the title.  
(6) **Waze removed** (owner, 14/12): Google Maps stays the only navigation  
app. The «Waze» button of 129.114 next to «Cómo llegar», its URL builder  
(`waze_url`), the payload key `waze` and its CSS are gone; «Cómo llegar»  
and «Ver las próximas paradas en Google Maps» are unchanged.  
No migration (new columns only). Tests: test_v129_115_preasignacion (the  
rule against regla.js, the zone routes, band, Fiorino limit and next trip,  
hysteresis, manual and departed orders, pause/resume, parcels, the trigger  
and the flag; the town routes: Centenario, Plottier – Senillosa together,  
next trip and Fiorino limit, a departed route, pause and manual pin,  
weekday gating and the board trigger, orders packed earlier in the week); test_v129_114_ruta_sugerida and  
test_v129_105_ubicaciones (no `waze` any more).

## 19.0.1.129.116

19.0.1.129.116: fixes of the review of 14/12 (revision-fable-2026-12-14,  
owner-approved) and an OCR bug seen in production the same day. Also  
releases 19.0.1.129.112 (own-account CVU/CBU, entry above).  
(1) **OCR: a value printed before its label** (production, wa message  
16197). A Coinag receipt photo puts the destination holder's name on the  
line BEFORE «Titular destino:»; the company's holder fell on the payer's  
side, the customer's payment was flagged `payer_own` and auto-ignored as  
«cuenta propia». `_sections` (models/ocr_comprobante.py): a holder or  
bank label of one side with nothing after its colon, followed by another  
labeled field, takes the bare value line before it (a heading alone,  
«Destino:», owns nothing before it). The same receipt read «importe: -1  
60700,00» as 60.700: a 1-3 digit head split off a labeled amount is  
joined again (160.700), as a doubtful read («Revisar importe»). Replayed on  
the 7.662 receipt texts of production: only that receipt and one more of  
the same layout change.  
(2) **Pre-assignment in a cron** (review C1, C2, M6). The recompute ran in  
a postcommit hook inside the packer's «Terminar armado» request and  
waited for the advisory lock without a limit; a failed recompute was  
lost. Now a packed order only triggers the cron «Planificación:  
preasignación automática» (data/preasignacion_cron.xml, `_trigger()`);  
the cron worker runs it on its own cursor with `lock_timeout` 5 s,  
retries serialization failures, deadlocks and lock timeouts up to 3 times  
on a fresh transaction, and logs anything else without raising (never  
deactivated by failures). It also runs every 5 minutes as a safety net  
(an order released from «retenido», a customer assigned, a location  
confirmed, a driver change, a route that left); off or paused it does  
nothing. «Reanudar» still recomputes at once, with the same lock timeout.  
Práctica keeps every cron off: there it only runs on «Reanudar» unless  
this cron is turned on.  
(3) **Customers together and the Fiorino** (M2; owner, 14/12: a  
customer's orders always travel together). When keeping them together  
would take the Fiorino over 84 bultos, the customer's whole pending group  
goes to the other zone. When one of the customer's orders is already  
fixed on the Fiorino (by hand, or loaded), it is never moved and the new  
orders join it even over 84; the planning board then shows «Fiorino: N  
bultos, pasa el tope de 84» on that route (views/rutas_app.xml, the amber  
note of the band) so the dispatcher decides.  
(4) **Third trip** (M3): a zone's or town's third trip keeps the driver;  
TRIPS has no «3», the trip stays «2» internally (screens say «Ruta N»),  
and a zone's own earlier trips are no «Ojo» twins.  
(5) **Zone routes** (M5): a new zone or town route is created inside the  
savepoint of its first order (a refused order leaves no empty route), the  
stop's zone joins the route's `zone_ids` (the driver app's title), and an  
order moved from another zone route passes `_planning_can_take`.  
(6) **«Ruta N» never repeats** (M4): unique (company, date, day_number);  
a number taken by a concurrent transaction is refused and the next one is  
tried; a route moved to another date takes that day's next number.  
migrations/19.0.1.129.116/pre-migrate.py renumbers repeated numbers  
(production has no day_number yet).  
(7) **Self-dispatch** (M1, M10): a route whose load was ticked for its  
self-dispatch driver (`_skip_dispatch_fill`) leaves in the route's order,  
as «Iniciar ruta» says («Sale con el orden de la ruta»); a load ticked by  
hand still leaves in reverse of the loading. «Controlado» by somebody  
else on such a route records that user as the checker, not the driver.  
(8) «Ruta sugerida»: `osrm_table` also catches `http.client.HTTPException`  
(OSRM restarting mid-answer gives the notice, not a 500).  
Tests: test_ocr (values before labels), test_v129_115_preasignacion (the  
cron trigger path, a failing recompute, retry, off/paused, customers vs  
the Fiorino, third trip, zone_ids and no empty route, unique «Ruta N»),  
test_autodespacho_salida, test_v129_114_ruta_sugerida.

## 19.0.1.129.117

19.0.1.129.117: the order cards of «Planificación» (/rutas), redesigned  
after the owner tried 129.116 in práctica («la letra muy apretada y mucho  
espacio vacío»). The grip, the text, the amount and the menu sat side by  
side in one row, so on the PC (240 px cells) the text column was ~80 px  
and broke every two words while the rest of the card stayed white; on the  
phone the amount and the menu also ate the text's width. Now one card  
(`.rt-card`, static/src/rutas/rutas.css) for the depot and the routes, at  
every width: the customer on top (16 px, bold) with a quiet «Mover a…»  
icon at its right, the whole address, then the order, parcels and packing  
time with the amount aligned right (tabular), the customer's notice as an  
amber line and the chips last; the grip sits in the left gutter. 280 px  
grid cells on the PC. The planning data adds `meta_bits` to the depot  
and stop cards and `notice` to the stops (the stop's notice used to sit  
inside the meta line); `meta` stays. Same information and controls; no  
migration.

## 19.0.1.129.118

19.0.1.129.118 (owner, 15/12/2026): a second «Novedades» entry,  
«Asignación automática de rutas» (/novedades/rutas, template  
`novedades_rutas` in views/novedades.xml, one line in  
controllers/novedades.py ENTRIES; newest first, so it heads the index and  
brings back the Inicio tile's «Nuevo»). The project status of 15/12 told  
to the whole staff (dispatcher, depot, drivers): Neuquén orders fall into  
Zona A or Zona B, the Fiorino's 84 bultos, a customer's orders together,  
Centenario on Fridays and Plottier – Senillosa on Thursdays, what the  
dispatcher keeps deciding, «Reanudar» / «Pausa» (paused until the  
dispatcher starts it), «Ruta sugerida» for the drivers and what comes  
next. The map is static/src/img/novedades/rutas-mapa-neuquen.jpg (1400 px JPEG,  
from the 2400 px PNG of the status report); tapping it opens  
rutas-mapa-neuquen-grande.jpg (2400 px). Its legend and the zone cards use the  
map's colours (static/src/kit/novedades.css, nv-zone, nv-legend, nv-sw).  
The wording says «ciudad», never «pueblo». Read only; no migration.  
Tests: test_v129_54_novedades (the entry renders for staff, is listed  
first, 404 for a portal account, the map is under 350 KB).

Capacitación (views/proyecto_paginas.xml): the practice shortcut and the
section eyebrow say «Práctica» instead of «Practicá sin miedo» (owner,
15/12/2026).

The «rutas» entry says the pre-assignment orders, it does not restrict
(owner, 15/12/2026): it pre-loads the packed orders into two routes and the
dispatcher keeps full control of each route's final plan. The Fiorino's 84
bultos bind only the pre-load; loading more by hand is allowed and the
board only warns.

The «rutas» entry adds «2 · Cómo se calcula la línea» (the 155° base line,
the 250 m search within ±3 km, the load formula, the brake, the Fiorino's
reference and what leaves the assignment; .nv-formula in novedades.css),
drops the «Hoy: en pausa» note (running since 15/12) and has no index
(owner, 15/12/2026).
The map shows only Neuquén capital, where the assignment works (owner,
15/12/2026): rutas-mapa-neuquen.jpg 1400 px (244 KB), rutas-mapa-neuquen-grande.jpg
2000 px (544 KB), bigger labels for the phone; the legend drops the other
cities, which keep their own Thursday / Friday routes.

## 19.0.1.129.119

19.0.1.129.119 (owner, 14/12/2026, «acreditar siempre»; informe  
proyectos/comprobantes-sin-acreditar-2026-12-14, tasks 1–8): every  
transfer receipt the staff uploads is credited at once and lowers the  
balance. What does not add up no longer stops it:

1. models/acreditar.py `_distri_credit`: the warnings of  
   `_distri_credit_review` (amount not read, doubtful or different from the  
   typed one, an old date, a possible twin in the report, a  
   held twin, a customer in doubt, the balance in favor) and the «más viejo  
   que ayer» error of who is not an approver become the card's  
   `credit_mark` (new text column, one reason per line; `Warn` carries the  
   short reason of each warning, `_distri_credit_marks` adds any balance in  
   favor and a payer's CUIT of another customer). Still blocking: the  
   operation already credited or authorized, the same image or receipt  
   already linked or registered, a transfer already in the report, another  
   destination account, no customer or the generic one, no amount; and  
   (owner, 16/12) a payment registered by hand in a non-MP bank journal  
   that may be the same transfer (`_distri_bank_twin_warnings`) blocks who  
   is not an approver, the driver's automatic credit included: an approver  
   credits it marked. The  
   driver's «inmediato» rule credits an amount not read too (the one he  
   gave). The board wizard and «Cobrar» still ask before crediting. The  
   board shows «Marcado para revisar» on the card and the form lists the  
   reasons; «Auditoría de cobros › Acreditados con marca»  
   (views/acreditar_siempre.xml) lists the marked ones not verified  
   against the report. ingresos_reporte.py no longer keeps an old receipt  
   for an approver.
2. models/subir_v126_1.py `_distri_staff_upload`: whoever may credit  
   credits what he uploads with a customer, without the page's  
   «acreditar=1» (a shared photo stayed «subido» on 14/12).
3. models/acreditar.py `_distri_forwarded_sure` / `_load_rows`: after a  
   report, a pending «Revisar» income of a staff photo confirms itself when  
   the receipt has the same operation number, the same amount and customer,  
   and the payer's CUIT already paid that customer; every guard of a  
   person's confirmation applies.
4. `_distri_credit_day`: a date read more than 7 days before the arrival  
   (or after it), or with a doubtful reading, gives way to the arrival.
5. static/src/reparto/app5.js «Sacar foto» of «Mis comprobantes a  
   reclamar» no longer sends the whole debt as the receipt amount: the  
   driver may type it (empty: read from the photo). models/comprobante_app.py  
   keeps the driver's amount as `distri_amount_typed`; the claim rows say  
   when the photo reads another amount (`_distri_amount_note`).
6. `_tie_hand_verified` / `_distri_fix_credited_amount`: the report's  
   amount corrects a credited receipt of the same operation (the same  
   payment posted again with its number, card and receipt amounts, notes);  
   auditoria.py counts it «verificado».
7. `_propose`: the customer chosen by who uploaded the receipt wins over  
   the report's proposal (CUIT, payment link); the income gets a  
   `conflict_note` and waits in «Revisar».
8. «Ya estaba cargado» is amber and, for a receipt still pending, offers  
   «Acreditar» (/comprobantes/repetido/<attempt>/acreditar, only for the  
   user whose upload of the same file was refused).

New column `credit_mark` (no migration: empty for what was credited  
before). Tests: test_v129_119_acreditar_siempre.

## 19.0.1.129.120

19.0.1.129.120 (owner, 17/12/2026): «Pasar a reparto» for parcels. Order  
entry stays as it was; on the planning board (/rutas) administración and  
gerencia turn an «encomienda» into a normal delivery with one tap, and  
back (models/encomienda_reparto.py):

1. A parcel whose destination (`_distri_parcel_town`) is one of the  
   cities we deliver to (Neuquén, Centenario, Plottier, Senillosa; accents,  
   case and «Nqn» ignored) shows the amber chip «Ciudad de reparto».
2. Every parcel card (depot, and routes still at the depot) shows «Pasar a  
   reparto» (`action_distri_encomienda_a_reparto`, route  
   /rutas/accion/reparto): the manual override of models/encomienda.py  
   turns the parcel off, «Soy del interior» is cleared (remembered), carrier  
   and «Paga el envío» follow; name, DNI and destination stay. A stop the  
   pre-assignment put there («auto») is released and the pre-assignment is  
   triggered, so the order is placed again as a delivery; a stop the  
   dispatcher chose stays. Chatter: «Pasado de encomienda a reparto por …».
3. «Volver a encomienda» (`action_distri_reparto_a_encomienda`,  
   /rutas/accion/encomienda) undoes it, chatter too.
4. Checked on the server (model and route): only administración and  
   gerencia; refused for a dispatched parcel, a delivered order, or an  
   order on a route that left or whose load was controlled or ticked.

New columns `distri_encomienda_a_reparto`, `distri_encomienda_pedida_antes`  
(no migration). Also: Capacitación no longer quotes the removed «Subir /  
Bajar una parada» buttons, novedades.css uses `--dn-tint` instead of the  
undefined `--dn-plane`, and test_v129_52_listas expects the 129.69 rule  
(a cigarette without a price in the customer's lists takes General; owner  
confirmed 16/12). Tests: test_v129_120_encomienda_reparto.

## 19.0.1.129.121
Nueva venta (PC sheet): on the exit options (Mostrador, Armar, …) the  
arrows only move the focus and Enter never picks an exit; the space bar,  
Alt+1…Alt+n or the mouse pick it, and Enter with an exit already chosen  
moves on. With none chosen it shows how to choose (static/src/nueva_venta/  
planilla.js; node checks in tests/data/planilla_v129_53.js).

«Pagada con saldo a favor»: a reconciliation made by «Aplicar a cuenta»  
(`distri.a.cuenta._aplicar`) is flagged  
`account.partial.reconcile.distri_saldo_a_favor` (models/saldo_a_favor.py),  
and a sale paid that way reads «Pagada con saldo a favor» instead of  
«Cobrado» in Mis ventas, /pedidos, /facturas, the invoice printout, the  
public order page, the mostrador done page, the depot delivery screen and  
the /rutas chip. migrations/19.0.1.129.121 flags the existing ones (only  
the flag; amounts and balances untouched). Tests:  
test_v129_121_saldo_a_favor.

## 19.0.1.129.122
«Ruta sugerida» phase 2: /rutas/recorrido/<id> (controllers/recorrido.py,  
models/ruta_plan.py, views/recorrido_app.xml) shows the route on a map  
(Leaflet 1.9.4 vendored in static/src/lib/leaflet; tile URL in the system  
parameter `distri_pedido.mapa_teselas_url`, OSM by default) with the visit  
order. Administración and gerencia can reorder and save it  
(`distri.route.stop.plan_position`, route `plan_saved_at` /  
`plan_saved_by_id`; no migration) or drop it; the driver's suggested route  
(`_distri_suggested_route`) follows the saved order. With no saved order  
the page compares against the automatic one; real km is an estimate, and  
doubtful locations show a warning. /rutas: «Ver recorrido» on each route  
with stops. Tests: test_ruta_sugerida_fase2.

## 19.0.1.129.123
«Enlace de Google Maps» on the customer's contact form (Contactos →  
Editar, «Ubicación y entrega»): paste the shop's Google Maps link (full  
URL, maps.app.goo.gl / goo.gl/maps short link, or «lat, lng» text) and, on  
save, the location is taken from it, confirmed, with fuente  
`enlace_google` (chatter: «Ubicación (enlace de Google)»). The link wins  
over Latitud / Longitud typed in the same save; emptying it keeps the  
location. models/enlace_mapa.py reads the point (the place's `!3d…!4d…`  
first, the `@lat,lng` map centre last); short links are opened without  
following redirects, https only, only Google's hosts, 3 hops of 5 s at  
most. Points outside the delivery area, unreadable links and short links  
that cannot be opened are refused with a form error and nothing is saved.  
The customer card shows «Abrir enlace de Google Maps» and, when Google  
found the place by its address and the location still comes from that  
link, «Ubicación tomada de una búsqueda por dirección en Google: conviene  
verificarla.» New columns `res.partner.distri_maps_link`,  
`distri_maps_link_kind` (no migration). Same permissions as the form's  
coordinates. Tests: test_v129_123_enlace_ubicacion.

## 19.0.1.129.124
«Bultos por unidad» (`product.template.distri_bultos_por_unidad`, default  
1, never below 1; product form, next to «Lista personal»): how many closed  
boxes one sale unit holds. On 17/12 (S01365) 2 × «Cerveza Corona 710 cc.  
(10 bultos)» read «2» on /armado and 2 boxes were packed instead of 20.  
With N > 1 every quantity of /armado is in boxes: «Tradicional» and  
«Tarjetas» show ordered × N with «BULTOS» under it, the name without the  
pack wording (models/bultos_por_unidad.py, `nombre_sin_pack`: «10 bultos  
…», «10 Pack …», «(10 bultos)», «x 10 bultos», «x 10 cajas», «Palet …»,  
«(1palet)»; the full name when nothing sensible is left) and the chip «2  
packs de 10 · así figura en la factura»; «FALTAN x», «x/y», «Listo, N»,  
«Faltan todas», the order list's small orders and the total («1 producto  
· 20 bultos») too. «Faltantes del día» stays in packs with the full name,  
since it is also used for purchasing. Pack lines sort by that name.  
«¿Cuántos bultos hay?» offers multiples of N and a typed count must be  
whole packs («Contá packs enteros de N bultos.»), the same in «¿Cuántos  
bultos faltan?»; the phone sends the boxes and the server checks them  
again (/sync, /falta) and stores packs, so the order, the invoice, prices  
and balances stay in sale units. Lines of 1 box per unit (and lines in  
another unit) render byte for byte as before. migrations/19.0.1.129.124  
sets N on 15 products by id (10: 921, 697, 698, 1041, 695, 692, 699, 693,  
690, 983, 691, 696, 694; 100: 1172; 75: 700), each only when its name still  
matches, and logs what it skipped; single closed boxes («Bulto Kiel x 25  
cartones», «Bulto x 30u. …») stay at 1. Tests:  
test_v129_124_bultos_por_unidad.

## 19.0.1.129.125
«Planificación de rutas» (/rutas) in horizontal lanes, the design the owner  
approved on 18/12 (maqueta-horizontal, proyectos/planificacion-horizontal-  
129-125). From 1024 px the toolbar (day, search, zone chips, «Nueva  
ruta») and «Por asignar» are one sticky block under the navy bar, so the  
orders to assign stay in view while the page scrolls the routes under  
them. «Por asignar» is a lane of 198 × 42 cards (checkbox, customer, zone  
· address, «N b»), with its own scroll past ~5 rows; each route of the  
day is a full-width lane: a 150 px header (key badge «N», «Ruta N ·  
Chofer», «N pedidos · N de CAP bultos», a capacity bar when the vehicle's  
limit is known, today the Fiorino's `…_fiorino_bultos` with the  
pre-assignment on or off, and its state) and EVERY stop as a 168 × 42  
card with only the customer and the address, wrapping onto as many rows  
as needed. Order, bultos, amount, chips and notices are in each card's  
tooltip; locks (ticked on the truck), «auto», visit states and stops  
added on the road are small marks. Driver, prints, «Ver recorrido»,  
zones, «Dejar fijos», «Nuevo viaje», «Borrar» moved to each lane's ⋯  
menu; twin, sibling, Fiorino and «Quedan en el depósito» notes sit under  
the cards. Routes on the road are lanes too (after the ones at the  
depot); the ones that came back are folded in «Rutas que ya volvieron».  
Below 1024 px the blocks stack with touch-size cards and a visible  
«Mover a…» menu.  
Assigning: click picks a card, Shift+click a range in the lane,  
Ctrl/Cmd+click one more; a navy bar at the bottom says «N pedidos · N  
bultos · Mover a [1] [2] …» and the keys 1–9 send the selection to «Ruta  
N» (Esc lets it go). One request per batch (`mover_varios`,  
`distri.route.planning_move_many`): each order goes through the same  
`_planning_move_group` as before (same customer together, held orders,  
pickups, «Pausa», «Dejar fijo»), one that does not pass stays and is  
named. After each move «Deshacer» (10 s, also Ctrl+Z) moves them back  
with the same rules (`deshacer`, `planning_undo`). The drag is now made  
with pointer events (mouse, pen, touch after a long press) instead of the  
browser's drag and drop: a ghost «N pedidos · N bultos», the mouse wheel  
scrolls the page while dragging, the page scrolls by itself near the  
edges (faster closer to them), and the lane under the pointer turns green  
with «Soltar: +X bultos → Y de CAP» (amber over the capacity). The board  
does not refresh during a drag or with a selection; prefers-reduced-  
motion is respected.  
«Reabrir carga» (lane header and ⋯ menu; `planning_reopen_load`): a  
route «Asignada» whose load was «Controlado» and did not leave goes back  
to planning, with a reason; administración and gerencia only. The  
control is cleared (who, when and why in `load_reopened_by_id`,  
`load_reopened_at`, `load_reopen_reason`, `load_reopen_count` and the  
chatter), the ticks stay and the depot controls the load again.  
«Sumar a la ruta en reparto»: dropping (or «Mover a…») an order on a  
route «En reparto» asks the planner to confirm («La Ruta N ya salió …
¿Seguro que querés sumarle este pedido?» · «Sí, sumarlo») and adds a pending stop at the end, marked on  
`distri.route.stop` (`added_on_road`, `on_road_handoff`,  
`added_on_road_by_id`, `added_on_road_at`). It enters the route's cash  
and settlement like any stop. The driver's phone gets it without  
«Actualizar la ruta»: app4.js hands the stops of its 30 s poll after the  
departure to app3.js (`onRouteStops`), which downloads the route and  
shows «Se sumó a tu ruta: ….» (`added_note`). Never on a closed or settled route  
(those keep «Reabrir para el repartidor»); no undo on the road. New  
columns and one new model only, no migration. Tests:  
test_v129_125_ruta_en_reparto, test_v129_125_planificacion_carriles.

Owner review in práctica: the cards are wider (236 px in «Por asignar»,
224 px on a route) and show the address on up to two lines; the role's
bottom bar is gone from /rutas (the navy bar carries the apps); the
pre-assignment notice is now a toolbar button («Pausar preasignación» /
«Preasignación en pausa · Reanudar», the explanation in its title); the
selection bar and «Deshacer» hide while a dialog is open, so «Sumar a la
Ruta N, en reparto» is never covered.
The routes «En reparto» fold under «Rutas en reparto» (closed by default,
its state kept across refreshes), so they take no room and no order is
dropped on them by mistake; the «Mover a…» menu and the selection bar
still reach them, always with the confirmation.
An empty «Por asignar» is one thin line: «No hay pedidos por asignar.»
«Ver detalle» (toolbar, remembered on the PC) widens the cards and adds
order · bultos · «armado HH:MM por X» · amount and the labels («Volvió de
una ruta», «Encomienda», «N pedidos de este cliente»).

«Sacar de la ruta en reparto» (owner, 18/12: «lo mismo con un pedido que
ya salió»): a stop of a route «En reparto» still pending with nothing
recorded (no visit, cash, transfer, returns, parcel or driver payment;
`_planning_road_movable`) has the checkbox, the drag and the «Mover a…»
menu again, to «Por asignar» or to another route (at the depot or on the
road). One dialog per move: «Sacar de la Ruta N, que ya salió · ¿Seguro
que querés sacarle este pedido? Está repartiendo: desaparece del celular
del repartidor y vuelve a «Por asignar».» · «Sí, sacarlo» («sacarlos» for
several; «Pasar de la Ruta N a la Ruta M, que ya salieron» · «Sí,
pasarlo» when both ends are on the road). The server refuses it without
the confirmation (`handoff`, «confirmá que querés sacarle el pedido»), on
a route that came back, and for a stop already visited. The stop is
unlinked as on a route at the depot, so the route's cash, settlement and
counts no longer have it; the customer's other pending stops on it
follow. The chatter says who took it off and where it went, and
`distri.route.removed.stop` keeps it. The driver's phone drops it on its
poll (app3.js `onRouteStops` downloads the route again: «Se sacó de tu
ruta: <cliente>.»). A visit the phone saved offline for that stop is
rejected when it syncs («<cliente> (<pedido>) se sacó de tu ruta a las
HH:MM …»): it stays open in «Cambios rechazados de la app» with its cash,
on the phone and for administración, and the route is not settled until
it is resolved; a «Llegué» for it is only noted. No «Deshacer».

## 19.0.1.129.126

«Venta en mostrador» never goes to a route by itself (S01473, Chapelco
19/12; 8 of 40 counter sales since 15/12): `action_distri_counter_sale`
packs and invoices the sale before the depot form is posted, and writing
«armado» triggered the automatic pre-assignment, which ran a second later
and put a Neuquén customer with a confirmed point on a route
(«Preasignación automática: va en la Ruta N»); the depot then refused the
delivery («El pedido está en la ruta …»). The sale is now marked
`sale.order.distri_venta_mostrador` («Venta de mostrador») in the same
transaction, before the packing, and the automatic pre-assignment
(`distri.route._preassign_free`, the Neuquén zones and the towns' routes)
skips it. It stays in «Por asignar» and the dispatcher may still drag it
onto a route by hand. `distri_entrega` is not touched, so an unpaid
counter sale is still listed in «pendientes de mostrador» the same day.
«A armar» orders are pre-assigned as before. New column only, no
migration (the old cases are delivered). Tests: test_v129_126_venta_mostrador.

## 19.0.1.129.127
«Detalle» of a history row (`distri.cuenta.movimiento.detalle`, text,  
read only, not copied). From 01/04/2026 the AgilPedido order was typed  
into the note lines of the Online invoices; the owner (19/12) wants it  
on the old invoice as an internal note, as text, never as products.  
`scripts/online/cargar-detalle-facturas.sh <base> [--aplicar]` reads the  
posted invoices and credit notes of `online_respaldo` (read-only  
transaction), joins their non-empty note lines with « / » (the  
«Términos y condiciones» default and repeats dropped) and writes them on  
the row whose `origen_id` is the invoice's receivable line in Online and  
whose comprobante is its number (`_distri_load_detalle`); none or  
several such rows are skipped and listed. Dry run by default, no default  
database, production also needs CONFIRMO=1, a filled «Detalle» is never  
overwritten. «Cuentas» shows it under «Historia del sistema anterior»,  
line breaks kept, only when there is one; «Cuenta corriente ›  
Movimientos» has it as an optional column.
«Asignar pedidos armados de las zonas» (`distri.route.action_assign_orders`,
also the planning board's and the Rutas app's button) no longer takes a
«Venta en mostrador» (`distri_venta_mostrador`, 129.126); it stays in «Por
asignar» and can still be dragged onto a route by hand. Test:
test_v129_126_venta_mostrador.test_the_zone_button_skips_a_counter_sale.

## 19.0.1.129.128

Parcels («encomiendas»), owner 19/12. **Several guides per parcel**: a
parcel that leaves in more than one carrier ticket keeps every guide in
`distri.parcel.guide` (`distri.parcel.guide_ids`: photo, number, OCR and its
own attachments on the order and the route). Guide 1 is still copied on the
parcel's own `photo` / `guide_number` / OCR fields / attachments, so every
older reader keeps working; the WhatsApp text and the order's «Encomienda
despachada» message say «Guías N° A, B» and attach every guide, the
customer's page lists all numbers with one «Descargar guía N» button each
(`/pedido/<token>/guia?n=N`, default 1), the expense comment lists them,
the parcel form shows the guides and the search finds any number. The
route closes with at least one guide photo. Driver app (app3.js):
«+ Agregar otra guía» (photo and number each, «Quitar» from the second on,
at most 10); the dispatch event sends `guides: [{uuid, guide_number,
photo}]` (the photo only when new); the server matches by the guide's id,
else by its place, drops the guides the phone no longer has, and still
takes the old single `photo` payload (cached pages, offline queue), which
only touches guide 1. **One total cost** per parcel when Distrineuquén
pays: one «Encomienda» expense. **«El envío lo paga el cliente en
destino»**: a switch on the dispatch screen when Distrineuquén pays (or
when the driver marked it, to undo it). The driver decides alone: the
order's «Paga el envío» goes to «Cliente en destino» through the dispatch
(the admin-only toggle is not used), the parcel has cost 0 and
`payer_by_driver`, no expense, and the order gets an internal note «El
repartidor X marcó que el envío lo paga el cliente en destino» (unmarking
posts the opposite and Distrineuquén pays again, cost mandatory). An older
page never sends the switch and keeps the mark. The offline queue carries
it inside the event. Not `distri_pago_destino` (the goods), untouched.
migrations/19.0.1.129.128 creates guide 1 of every existing parcel from its
own fields (attachments shared, idempotent). Tests:
test_v129_128_encomienda_guias.

## 19.0.1.129.129

**Changing the date of several routes at once** (the routes list,
Planificación) failed with «Ese número de ruta ya existe ese día.». A
numbered route moved to another day drops its «Ruta N» and takes the next
one there; it was dropped with the ORM's False, which an Integer column
stores as 0, so two routes moved together both held (company, date, 0) and
the unique constraint refused the whole write. It is now dropped as NULL
(`distri.route.write`, models/planificacion.py), and the routes moved
together are numbered one after the other without counting the ones still
waiting (three routes to an empty day are Ruta 1, 2, 3, not 3, 4, 5); one
route moved alone and a write on the same date behave as before. Tests: test_v129_129_fecha_rutas.
Flaky test fixed: `TestRevisarSinVentana.test_saturday_order_is_still_there_on_monday`
dated its orders with a raw UPDATE right after `action_confirm`, which
writes `date_order = now` through the ORM. When that write was still pending,
`invalidate_recordset()` flushed it over the UPDATE and the confirmed
«Saturday» order came back dated with the real clock (listed as today's,
19/12). The helper flushes first and checks the date stuck; test_revisar's
`_fechar` does the same. Test: test_v129_129_fecha_pedido_prueba. No code
change.
**«Guías de encomiendas»** (Reparto › Guías de encomiendas, administración
and gerencia; models/encomienda_guias.py, views/encomienda_guias.xml): one
row per carrier guide (`distri.parcel.guide`, 129.128) with the day, order,
customer, town, carrier, number, who pays the shipping, the photo and
«Descargar». «Enviar por WhatsApp» opens wa.me with the customer's
WhatsApp (the parcel's, else the order's number) and the parcel's message
with every guide number plus «Descargá la(s) guía(s) desde tu pedido:» and
the order's personal link (/p/<token>, where each guide downloads). One
message per parcel: all of its guides get `wa_sent_at` / `wa_sent_by_id`,
the parcel is «Cliente avisado» and the order gets an internal note («Guías
N° … enviada al cliente por WhatsApp por X.»). Without a WhatsApp on file the
button is not shown and the server refuses it with a clear message;
«Marcar enviada» records a guide sent by other means. Filters: «Sin
enviar», «Enviadas», «Fecha», customer, number, order; group by day or
customer. The older «Avisar por WhatsApp» of «Encomiendas despachadas» also
marks the guides sent, and migrations/19.0.1.129.129 marks the guides of
parcels already notified (idempotent, only the new columns). New stored
related `dispatched_at` and `partner_id` on the guide. Tests:
test_v129_129_guias_encomiendas.
**«Pasar a reparto» for counter sales and depot pickups** (Planificación,
administración and gerencia; models/cambio_entrega.py). A «Venta de
mostrador» card (chip «Venta de mostrador») offers «Pasar a reparto (era de
mostrador)» in its «Mover a…» menu: `distri_venta_mostrador` is cleared, so
the automatic pre-assignment and «Asignar pedidos armados de las zonas» take
it like any packed order. «N para retirar ›» of «Por asignar» opens the
orders «Retira en el depósito» (up to 60), each with «Pasar a reparto»:
`distri_entrega` becomes «domicilio» and the order enters «Por asignar» (an
interior zone makes it a parcel by its rule). Refused with the reason, so
cash and caja stay consistent: delivered (at the depot, on a route, by
parcel, outside the system), cancelled, on a route that left or was
loaded, a payment registered on its invoice, or a customer of a zone
«Retiran en el depósito» (no button; the zone would put it back). The
pre-assignment runs after the switch; a chatter note says who did it.
Board actions `/rutas/accion/mostrador` and `/rutas/accion/retiro`. The
other transitions are studied in
docs proyectos/cambios-modo-entrega.md (not implemented). Tests:
test_v129_129_cambio_entrega.

## 19.0.1.129.130

**Reparto › Encomiendas** groups the parcel screens in one submenu (no
action of its own): «Despachadas» (was «Encomiendas despachadas»),
«Guías» (was «Guías de encomiendas», administración only as before) and
«Transportistas» (parcel carriers, still Sistemas-only with ui_v2 through
SISTEMAS_ONLY_MENUS). The moved menus keep their xml ids
(`menu_reparto_parcels`, `menu_reparto_parcel_guides`,
`menu_reparto_carriers`), actions and groups, so links and bookmarks keep
working; «Gastos del repartidor» is general and stays under Reparto. The
parcel note on the order now points to «Reparto › Encomiendas ›
Despachadas». Tests: test_v129_130_menu_encomiendas.
Inicio gets a tile **«Encomiendas»** («Guías despachadas y envío por
WhatsApp», controllers/tablero.py), shown by the «Guías» menu
(administración, gerencia), right after «Despacho» in the default order and
in the «Reparto» group. It opens «Guías» in the backend with the Reparto
menu bar on top («Despachadas» one click away); its root is the «Reparto»
app the «reparto» tile already takes, so «Todas las aplicaciones» does not
list it again. A saved per-user order without the key puts it after the
listed tiles.

## 19.0.1.129.131

**«Encomiendas»** on the design system (`/encomiendas`,
controllers/encomiendas.py, views/encomiendas_app.xml,
static/src/encomiendas/), owner-approved mockup «PantallaEncomiendas»:
one card per dispatched parcel with customer, city, order, when and by
which driver it left, carrier («Vía X»), who pays the shipping («Paga
Distri · $ N» / «Paga el cliente en destino») and a thumbnail of every
guide with its number (tap: the guide big, «Descargar»). Quick filters
«Sin avisar» (default), «Avisadas», «Todas» with counters, «Hoy», «7 días»
(default), «30 días», and search by customer, order or guide number.
«Enviar por WhatsApp» runs the 129.129 action (wa.me with every guide and
the order link, guides sent with who and when, «Cliente avisado», note on
the order); «Marcar avisada» is 129.129's «Marcar enviada»; without a
WhatsApp the card says so and «Marcar avisada» is the main button; a
notified card says who notified, how and when, with «Reenviar». The
guides now keep how they were sent (`wa_sent_how`: WhatsApp or other
means; new column, no migration). Phone first, with the bars, page head
and ⋯ menu of /rendiciones; on the PC the cards go in a grid.
Audience: administración, gerencia and, new, Sistemas (the guide actions
accept Sistemas too, `may_send_guides`); everyone else gets 403. Every
POST carries the CSRF token and checks access on the server; the photos go
through an access-checked route (`/encomiendas/guia/<id>`). The Inicio
tile «Encomiendas» now opens `/encomiendas` (Sistemas sees it too); the
backend menus Reparto › Encomiendas stay as they were. Tests:
test_v129_131_encomiendas_page.

## 19.0.1.129.132

«Mis ventas»: the totals (Pedidos, Importe, Cobrado, A cobrar) count every
order of the period. LIMIT (300) caps only the cards drawn: a month of
800 orders showed the totals of its last 300, about the same as the week.
The legend under the cards says the totals are of the whole period; typing
in the search box still recomputes them from the cards shown, and emptying
it brings back the server totals. No migration. Tests:
test_v129_132_totales_periodo.

## 19.0.1.129.133

«Mis ventas»: every order is reachable, the whole history included («Todo»).
The cards come in pages of LIMIT (now 100), newest first, with «‹ Anterior»
/ «Siguiente ›» and «Página 2 de 13 · Pedidos 101–200 de 1.261» under them
(`?pagina=`; a bad or out-of-range page shows the nearest one). Changing a
filter, the seller or the search starts on page 1. The totals stay those of
the whole period on every page (129.132). No migration. Tests:
test_v129_132_totales_periodo (TestMisVentasPaginas, TestMisVentasPaginasHttp).

## 19.0.1.129.134

Inicio (/tablero): the «Pagos sin aplicar» banner is gone (owner's request:
nobody read it). Counting it planned every candidate customer's credit
(`distri.a.cuenta._pendientes`, ~1300 queries, 1.5–2 s) on most Inicio
loads of administración, since any sale, payment or contact edit voided the
per-worker cache; the Inicio now renders in about 0.1 s for every role.
Removed with it: `pagos_banner`, `_pendientes_count` and its cache. Credit
is still applied when an invoice is posted (129.96), and the read-only
list stays at /tablero/pagos-sin-aplicar. No migration. Tests:
test_v129_134_inicio_sin_pagos; test_v129_96 no longer checks the banner.

## 19.0.1.129.135

Faster catalog («Nueva venta» and /pedido).
- Prices: a list based on another list (the «mayorista» ones) made Odoo
  search the base list's rules once per product (~1700 searches, 1.5–2.5 s
  for /nueva-venta/catalogo). `_precios_en_lote` now runs inside
  `rules_memo` (models/precios_lote.py): each list searches its rules once
  for the whole batch; `_compute_price_rule` still picks the rule with
  `_is_applicable_for`, so prices are identical (checked on the production
  data: 31 lists, 24,025 prices, 0 differences; 46,406 → 418 queries).
- Photos: Odoo does not load Pillow's WebP plugin, so a WebP product photo
  was kept unresized in every size (thumbnails up to 231 KB). A WebP
  image_1920 is now stored as JPEG on white (models/foto_sin_webp.py) and
  resized as usual. The 125 existing WebP photos are converted by a
  one-off script (scripts/correcciones), not by the update.
- The catalog thumbnails carry `?unique=<write_date>`, so Odoo sends them
  with a one-year cache instead of «no-cache» (≈4000 image requests a day).
No migration. Tests: test_v129_135_catalogo_rapido.

## 19.0.1.129.136

«Mis ventas» faster: the totals of the period (129.132) built each order's
payment label, whose «saldo a favor» part read every invoice's lines and
reconciliations (~4 queries per invoice: «Este mes» ran ~3000 queries,
2–3 s). The totals now take only the amounts (`_importes`), and the cards
of the page read their invoices, lines and reconciliations in one go
(`_precargar`). Same output (checked on the production data: 4 users, every
period, 2 states, 2 pages, 0 differences); «Este mes» 3064 → 99 queries,
about 0.5 s. No migration. Tests: test_v129_136_mis_ventas_rapido.

## 19.0.1.129.138

«Armado» by zone of the day (owner, 21/12/2026), behind
`distri_pedido.armado_zonas` (ir.config_parameter, OFF unless "1"). With it
off — or with the pre-assignment (`distri_pedido.preasignacion`) off or
paused — /armado is exactly as before: one group per city.
- Groups: Neuquén city splits into «Centro», «Oeste» and «Sin ubicación»;
  the parcels (encomiendas) go to «Centro»; Plottier and Senillosa are one
  group «Plottier – Senillosa»; Centenario stays its own. Every other city
  keeps its group, after these five, in the order of before.
- The Neuquén zone comes from the pre-assignment, read-only
  (`distri.route._preassign_forecast`, models/preasignacion.py, one call for
  the whole list): an order on a stop of one of today's zone routes takes
  that route's zone, also when the dispatcher moved it there by hand (zone A
  «oeste y norte» = «Oeste», zone B «centro y este» = «Centro»); else the
  side of TODAY'S line (the `distri_preassign_line` of today's newest zone
  route, the base line when there is no zone route yet) with the
  pre-assignment's own geometry, as `try_line` places a new order
  (projection >= line: «Oeste», else «Centro»). No usable point (confirmed
  or to confirm): «Sin ubicación». An order may change group during the day
  when the line moves. The customers' points are read with one search
  (`res.partner._distri_location_points`, the batched twin of
  `_distri_location`).
- «Orden del día»: a button next to the state chips (top of the list in the
  old design) opens a sheet with the five zones as tags. Any packer
  (grupo_armador) drags them (pointer events, touch too) or uses ▲▼ and
  «Guardar orden» (POST /armado/orden-dia, JSON for fetch, form fallback
  where each ▲▼ saves at once; only the five keys, each once).
  «Volver al orden automático» drops the choice. Stored in ONE parameter,
  `distri_pedido.armado_orden_dia` = {"fecha", "orden", "uid"}: it only
  counts on that Argentina date, so it expires by itself. Every phone gets
  it at its next refresh (60 s), or at once on the phone that saved it.
- Default order of the five (nobody chose one today), Argentina weekday:
  1. Thursday «Plottier – Senillosa», Friday «Centenario»;
  2. «Centro» and «Oeste», the one with more orders still to pack (para
     armar + en armado) first; a tie, «Centro» first;
  3. the other town group(s): Centenario, then Plottier – Senillosa;
  4. «Sin ubicación» last.
  Empty groups are not shown. Inside a group: en armado, para armar,
  armado, as before. «Siguiente pedido» (ui_v2): the same group first, then
  the following groups in the day's order, then the ones above.
No new model, no migration. Práctica: add `distri_pedido.armado_zonas` to
the INSERT list of practica/flags.sql. Tests: test_v129_138_armado_zonas
(and tests/data/armado_v129_138.js, Node).

## 19.0.1.129.139

External sellers never collect (owner, 22/12/2026): a seller of type
«Externo» (res.users distri_tipo_vendedor, e.g. sebastian) only sells; he
takes neither transfers nor cash. `res.users._distri_money_role(groups)`:
the seller group does not count for an external seller
(`_distri_is_external_seller`); any other group of the list still does (an
external seller who is also cashier, driver, packer or administración keeps
what that role gives). It backs the three checks of the money screens, so
every caller follows:
- `comprobante_subir.can_upload`: «Subir comprobante» (/comprobantes and
  every /comprobantes/* route, «Compartir con Distri» /comprobantes/
  compartir) answers 403; its Inicio tile and bottom-bar item, the «Subir
  comprobantes» of the customer sheet and of /verificacion are not drawn;
- `acreditar.can_credit` (`_in_groups`): «Acreditar» of an uploaded receipt;
- `cobrar.can_collect` (= CREDIT_GROUPS): /cobro and its routes (403),
  «Cobrar» of «Nueva venta» (phone and PC), of the order sheet and of the
  customer sheet, the backend «Cobrar» wizard, the Inicio tile.
Entry points that did not ask: «Subir comprobante» of «Mis comprobantes a
reclamar» on Inicio (models/reclamar_inicio.py) now asks can_upload, and
«Cobro en efectivo» of the accounts app (cuentas_app.js, three places)
follows the new `can_collect` of /cuentas/api (app_debtors, app_list).
Unchanged: «Reclamar por WhatsApp» and «Marcar llegó el comprobante» of
pending receipts (not a collection). The home-screen app's share target is
one manifest for everyone: an external seller's share is refused (403).
No migration. Tests: test_v129_139_externo_sin_cobros (and the adjusted
test_v129_20_vendedor_externo, tests/data/cuentas_v129_43.js).

## 19.0.1.129.140

«Venta en el local» (owner, 25/12/2026): who is not administración sells at
the counter, into his own caja (models/venta_local.py). New group
`grupo_venta_local` with a privilege of its own (security/grupos.xml): it
adds to the user's roles, implies none and nobody has it on update. It works
together with «Vendedor» (which opens «Nueva venta») and «Cajero» (the caja);
without «Cajero» it opens nothing.
- «Nueva venta» (phone and PC) shows him the exit «Mostrador», never «Ya
  entregado», prices, lists nor «Producto nuevo». The sale takes him as
  salesperson, as a seller's «A armar» does.
- `action_distri_counter_sale`: only a quotation he created, not yet
  confirmed, with his «Caja del día» open; it is repriced with the customer's
  list first. The packing, remito and invoice then run with sudo (same user).
- `distri_mostrador_user_id` (new column, no access outside sudo): who made
  the counter sale. /deposito/entrega/<id> and `action_distri_depot_delivery`
  let him deliver only those; the rest of /deposito, /deposito/mostrador and
  /pedidos/<id>/cobrar stay for administración (403).
- The cash enters his open caja in the same request, instead of at the next
  visit to /caja, so no other cashier can receive it. He does not receive
  the box of another cashier («Recibir plata»); drivers' settlements and the
  boxes of who is not a cashier stay as for any cashier.
- «Mis comprobantes a reclamar» (/deposito/reclamar and the Inicio block):
  also for him, always only his own.
A cashier without administración already had his own caja (open, count,
close); only the counter sale was missing. Administración and the users
without the group: no change. No migration.
Tests: test_v129_140_venta_local.

19.0.1.129.141: «Orden del día» of Armado shows «0 para armar» for a zone
with nothing to pack (QWeb dropped the zero and the count went blank).
