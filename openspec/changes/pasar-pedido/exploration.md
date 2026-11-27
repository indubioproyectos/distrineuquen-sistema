# Exploration: pasar-pedido

Hand an order between drivers, or between a driver and the depot, while a route is on_route.

Source: engram `sdd/pasar-pedido/explore` (id 1952), 2026-11-27.

## Current state (verified in addons/distri_pedido)

### Route and stop states

- **Route states** (reparto.py:17):
  - draft «Asignada» → on_route «En reparto». The phone's `depart` needs both load ticks.
  - on_route → closed. The phone's `close` needs zero pending stops.
  - closed → settled. The cashier's «Recibir plata» runs action_settle.
  - Admin or cashier can reopen a closed route back to on_route.
- **Route kinds:** route and depot. A depot route is one per user per day, and its stops are born already visited.
- **Stop states:** pending, paid, not_paid, already_paid, not_delivered, dispatched.
- **Stop delivery_state:** pending, delivered_code, delivered_no_code, not_delivered, dispatched.
- **What the phone can do in each route state** (reparto_sync._apply 249-260):
  - before departure: only load ticks and customer data;
  - on_route: visits, parcel, expense, receipt, close;
  - closed: only a receipt photo;
  - settled: nothing.

### Primitives that already exist

- **Removing a pending stop.** `distri.route.stop.unlink` (reparto.py:1263) already allows it on any unsettled route, in any route state. So the admin's manual workaround worked at ORM level. What's missing is a supported flow, UI, audit trail and phone handling.
- **Planificación board** (planificacion.py `_planning_move_one` 455-524). This is the closest existing primitive.
  - It already moves orders between routes with unlink + `_add_orders`, chatter notes and group moves.
  - But `_planning_check_editable` (133) refuses unless route.state == draft and there is no departure_controlled_at.
- **Leaving an order at the depot:** `stop._distri_leave_at_depot` (despacho.py:148).
  - It removes a pending stop, records a distri.route.left.order and posts chatter. The order becomes free (`_order_is_free`, reparto.py:393).
  - It is not state-gated itself. The gates are `_check_dispatcher` (draft only, not controlled) in action_leave_at_depot, and the UI.
  - `revisar.py:_distri_sacar_de_rutas` uses it for held orders. That path is draft only: «a route that already left keeps the stop».
- **Adding to a route:**
  - `route._add_orders` (416) skips an order already on the route.
  - `action_assign_orders` (398) already allows both draft and on_route.
  - A new stop starts with loaded=False, dispatch_checked=False and load_state none.
  - `create()` snapshots the amounts and red flags with `_refresh_amounts`. That runs only for pending stops, and again at every route download in `_app_payload`.
- **action_reassign** (1271) is unrelated to mid-route moves.
  - It only handles not_delivered + unloaded stops.
  - Its «Rendición» tab (views/reparto.xml 200-215) is visible only when the route is closed or settled.
- **Constraint `_check_one_active_route`** (1063). An order must not be on another unsettled stop, unless that stop is not_delivered + unloaded. So the old stop must be unlinked before the new one is created, as planning already does.

### Phone sync and refresh

- **Sync of a removed stop:** `reparto_sync._stop_for` raises «Ese pedido no está en la ruta» (237).
  - The event is not retried. It is recorded in distri.sync.rejection, and an admin must resolve it.
  - Rejected cash blocks cancelling the route and shows up in action_settle.
- **Where the phone app lives:**
  - static/src/reparto/app.js … app5.js plus sw.js, chained: app3 is the core, app4 the payments poll, app5 v2.
  - It is served by controllers/reparto.py. The `ASSETS` tuple builds an asset_version hash that busts the service-worker cache.
- **Endpoints:**
  - GET /reparto/api/route: the full route; it replaces S.route.
  - GET /reparto/api/load: the poll.
  - POST /reparto/api/sync.
- **There is no push. download() runs only:**
  - when the app opens;
  - on the manual «Actualizar»;
  - after sync flows;
  - from pollLoad, but only on the load screen (app3.js:1351), where it compares stop-id sets and downloads again.
- **After departure:** app4.js polls /api/load every 30 s on the visit screens. It applies only payments, rejections and route state; it does not compare the stop set. So a stop added or removed mid-route reaches the phone only on the next manual or startup download.
- **applyRoute** (app3.js:863) sets S.route = incoming, so removed stops vanish from the list.
  - S.local.visits and loaded entries for the vanished stop stay orphaned.
  - Events already in the outbox for that stop will be rejected by the server.

## What breaks if an order moves mid-route

### Safe by construction (order-level, not stop-level)

- Receipt code hash, salt and attempts: order fields (reparto.py:1169).
- Order amounts, the retained flag and the customer notice.
- delivery_state is computed from the last stop by id (reparto_cliente.py:242). So is the route status (datos_entrega 118) and «en camino» (pedido_link 179/282). A new stop has a higher id, so it correctly takes over.
- anular_venta (137) and cobro_efectivo (282/324/549) filter by route state != settled.

### Route totals

They recompute from stop_ids: stop_count, parcel_count, cash_*. A pending stop has cash 0, so moving one leaves cash_expected unaffected.

### Load control (breaks)

- A stop added to an on_route route has loaded=False. That gives load_missing, dispatch_missing, orders_summary and load_color a permanent «faltan bultos / sin cargar» flag.
- The phone's load tick is locked once departure_controlled_at is set (`_apply_load` 274).
- The /despacho check is draft-only.
- So a late stop can never be ticked unless these rules are relaxed.

### Left orders and stop_ref

Sync tolerates load ticks for removed stops only if a left-order record has stop_ref (`_apply_load` 269). Any other event for a removed stop is rejected: visit, receipt, customer, whatsapp.

### Other links to a stop

- **GPS:** distri.route.gps.stop_id is ondelete set null, so arrival points lose their stop. This is minor.
- **Receipt photos** (distri.whatsapp.message.distri_app_stop_id) can exist for a stop that is still pending, because a receipt event doesn't need a visit. The move must block or migrate them.
- **Things that exist only on visited stops:** promised transfers, returns, parcels (distri.parcel has a unique stop_id), driver cash payments (distri_driver_stop_id), cases and the double-cash note. So visited stops must NOT be movable. unlink() already refuses them.

### Unaffected

- **Red customer / previous debt:** snapshotted at create and refreshed at each download for pending stops.
- **WhatsApp notices:** order-level and route-state-based. Driver text was not verified for all templates.
- **Parcel (encomienda) pending stop:** movable like any other.

## Double verification with existing pieces

- **Load control pattern:** two independent ticks, driver (stop.loaded, via the phone) and depot (stop.dispatch_checked, via /despacho). They combine into load_state none / driver / dispatch / both, and a route can't depart without both. It can be reused as «giver releases + receiver accepts».
- **Missing pieces:**
  - The phone has no screen to confirm receiving a stop.
  - /despacho is draft-only.
  - Cashier flows are about money, and no money moves for a pending stop.

## Approaches

1. **Depot-mediated, reusing the existing primitives** (recommended).
   - **Driver → depot:** generalize «Bajar al depósito» to on_route, with a new `distri.route.handoff` log.
   - **Depot → driver:** add the stop to the target route through `_add_orders`, flagged as a «late stop» so load ticks are allowed after departure.
   - **Driver → driver:** both steps, with the order passing through the depot. That matches the physical truth: the bag is dropped at the depot.
   - **Double verification:** the origin stop goes to «en traspaso» (locked on the phone) until the depot confirms receipt. Then the receiver's two-tick load check applies.
   - **Phone:** compare the stop set and lock in the /api/load poll.
   - Effort: Medium-High, as 3-4 slices of 400 lines or less.
2. **Direct single-step «Pasar pedido» record** (proposed → released → received).
   - Strongest audit, and it matches how staff think about it.
   - It needs a new model, confirmation screens on both phones, and freezing the stop against visits while the transfer is proposed.
   - Effort: High.
3. **Minimal stop-gap.** Relax `_planning_check_editable` and the depot-leave UI to on_route, with a confirm dialog and chatter.
   - It has no double verification, which violates the owner's requirement.
   - The phone stays stale.
   - Effort: Low.

### Recommendation

Approach 1, delivered as chained slices:

- **S1, server core:**
  - guards: pending stops only; no visit_uuid, no receipt photo, nothing in the outbox;
  - unlink before create;
  - the late-stop flag;
  - the handoff log and chatter;
  - tests.
- **S2:** depot and planning UI, with the depot confirmation.
- **S3:** phone lock and refresh through /api/load, and the receiver's tick on the late stop.
- **S4:** driver → driver convenience.

Approach 2 is the end state if the owner wants a one-tap driver → driver handoff.

## Risks

- **Phone race:** an offline visit can arrive while the stop is being moved. It needs a lock the phone acknowledges before the move, or a clear rejection that keeps the stop on its origin route.
- **Load control:** relaxing the late-stop rules must not weaken the pre-departure double check.
- **No push:** the poll runs every 30 s, and only on the visit screens.
- **Stop ids:** the last stop drives delivery status, so a move must always create a new stop and never reuse one.
- **Receipt photos and GPS** on pending stops need explicit handling.
- **Asset cache:** new JS must be added to ASSETS.
- **Permissions:** who may start a transfer and who may confirm it is still undecided.

## Open business questions

1. Who confirms on each side? Must the two confirmers be different people?
2. Is passing through the depot acceptable for driver → driver, or is a direct handoff in the street needed?
3. Does the receiving driver see the order immediately, or only after both confirmations?
4. Can a not_delivered stop be passed mid-route, or only pending ones?
5. A pending stop with a receipt photo or cash already announced: block, or allow with a warning?
6. A draft target route whose departure is already controlled: allow adding to it, or only on_route targets?
7. Must the customer be notified by WhatsApp?
8. Is a reason required? A limit? A report for management?
9. Depot → driver on an on_route route: is the depot tick required before the driver may deliver?
10. The receiving driver has no open route yet: auto-create one, or require it to exist?
