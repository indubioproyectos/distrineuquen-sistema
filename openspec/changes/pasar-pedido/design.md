# Design: Pasar pedido (mid-route order handoff)

## Technical Approach

A new `distri.route.handoff` record (proposal approach 2) freezes the origin stop when it is created. Creating it also authorizes it (decision Q8). It stores two independent marks. The second mark triggers completion: retire or unlink the origin stop, then create the target stop. All code is additive in new files that `_inherit` existing models, following the pattern of `reparto_gps.py` and `reparto_sync.DistriRouteRejections`. The flag helper mirrors `reparto_v2.reparto_v2_on`.

## Architecture Decisions

| # | Topic | Choice | Rejected | Rationale |
|---|---|---|---|---|
| 1 | Model | `distri.route.handoff` (mail.thread). States: `authorized → given → done`, plus `cancelled`. There is no `requested` state (Q8). | Keep `requested` | Nothing would ever create it in v1. |
| 2 | Mark order | Marks are stored independently (`given_*`, `received_*`), so they can arrive in either order. `given` means only the giver's mark exists. `done` means both exist. | Strict giver-first order | Offline phones sync out of order. Rejecting a valid receive would create a `distri.sync.rejection`. |
| 3 | Freeze | Stop field `handoff_out_id`. Frozen = handoff in `authorized`/`given`. A retired stop stays frozen after `done`. | A new stop state | `STOP_STATES` drives settlement and the phone. A new state would ripple everywhere. |
| 4 | Money | Cash: none can exist on a movable stop, so completion asserts it. Receipt photos move with the order. | Photo stays on the origin | See section 4. |
| 5 | Late stop | Completion creates the target stop with both ticks: driver tick = receiver's mark, depot tick = giver's mark. | Relax `LOAD_LOCKED` or `/despacho` | Two different people still confirm, so the pre-departure rule (`despacho._check_ready_to_depart`) is untouched. |
| 6 | Phone | New `app6.js`, which wraps `window.RepartoExt` hooks and runs its own 30 s poll. | Edit app3/app4 | Leaves the working app files alone. A cached old page simply ignores the feature. |
| 7 | Depot marks | Buttons on the back-office handoff form, for authorizers only. | `/despacho` panel | `/despacho` only handles draft routes (`_despacho_routes`). Building a panel there costs lines. |
| 8 | Target route | Resolved and, if needed, created at creation time, not at completion. | Create at completion | The receiver's phone needs a route to show «recibí» on. |

## 1. Model `distri.route.handoff` (`models/pasar_pedido.py`)

Fields:
- `order_id`
- `origin_kind` and `target_kind`: `driver` or `depot`. depot→depot is not allowed.
- `origin_route_id`
- `origin_stop_id` (set null on delete) and `origin_stop_ref` (Integer that survives the unlink, like `left.order.stop_ref`)
- `origin_stop_state`
- `target_driver_id`, `target_route_id`, `target_route_created`, `target_stop_id`
- `authorized_by_id` / `authorized_at`
- `given_at` / `given_by_id` / `given_via` (app or screen)
- `received_*`, with the same three fields
- `money_warning` (snapshot), `money_moved`
- `cancel_*`
- `company_id`

Constraints:
- `models.UniqueIndex("(order_id) WHERE state IN ('authorized','given')")`, as in `auditoria.py`.
- Python check: the origin and target drivers differ.

Stop additions:
- `handoff_out_id` (the freeze)
- `handoff_in_id` (marks a late stop)
- computed `handoff_frozen`

Guards in `create()`:
- The user is an authorizer (`grupo_administracion`, `base.group_system`, `grupo_gerencia`) or superuser. The flag is ON.
- Driver origin: route `kind=route` and `state=on_route`. The stop is `pending`, or `not_delivered` and not `unloaded`.
- Depot origin: `route._planning_can_take(order)`.
- The target route does not already hold the order. This covers `_order_once` for a retired stop coming back.
- Lock the stop row with `SELECT … FOR UPDATE`, then write `handoff_out_id`.

## 2. Completion `_distri_complete()` (inside a savepoint)

1. Lock the origin stop and re-check the guards. The stop state must be unchanged, with `cash_amount == 0` and no `_distri_driver_cash_payment()` (`efectivo_a_rendir.py`). There must be no open `distri.sync.rejection` on the stop.
2. Collect `receipt_photo_ids`. This is needed because unlinking sets `distri_app_stop_id` to null.
3. Handle the origin stop:
   - `pending` + driver target: `unlink()` (`reparto.py:1263` allows it).
   - `pending` + depot target: `_distri_leave_at_depot(reason)` (`despacho.py:148`). This leaves a left-order record and the late-tick tolerance.
   - `not_delivered`: write `unloaded=True`. `reassigned_stop_id` is written after step 4. This passes `_check_one_active_route` (`reparto.py:1064`).
4. Driver target: `Stop.create(...)` directly, not `_add_orders`, which silently skips. Values: sequence = max + 10, `handoff_in_id`, both ticks (`loaded`, `loaded_at`, `load_sequence` = max + 1, `dispatch_checked*` = giver). The zone and left-order cleanup copy `_planning_move_one`. The new id is always the highest, so the last stop by id wins in `reparto_cliente`.
5. Repoint the photos (section 4) and set state `done`.
6. Post chatter on the order and on both routes.

If completion fails, the mark is still kept. The phone gets a `WarningNote`, and the form offers «Completar» or «Cancelar».

## 3. Freeze and sync (`models/pasar_pedido_sync.py`, `_inherit distri.sync.event`)

`_apply()` runs a pre-check before `super()`:

| Event | Frozen stop | Handed stop (`origin_stop_ref` match) |
|---|---|---|
| visit, parcel | `UserError(FROZEN)`, which becomes a rejection | `UserError(HANDED)` |
| receipt | applied (it moves at completion) | attached to `target_stop_id` |
| load, arrive | pass through (the load is locked anyway) | note «se pasó a X», no error |

Messages:
- FROZEN: «El pedido %s se está pasando a %s: no lo entregues ni lo cobres. Si ya lo entregaste, avisale a administración para que cancele el pase.»
- HANDED: «El pedido %s ya se pasó a %s: esta visita no se guardó…»

The stop stays on its origin route. Any cash rides on the rejection, which already blocks the origin settlement (`DistriRouteRejections.action_settle`).

`_apply_close` refuses while the route has an in-flight handoff, either as origin or as target.

## 4. Money attached (risk 3)

**Cash.** A movable stop holds no server-side cash:
- `pending` has no visit.
- A `not_delivered` visit is forced to `cash_amount=0` and `transfer=False` (`reparto_sync._visit_values:494`), and its driver-cash payment is voided.

Cash announced after the freeze arrives in a rejected visit. It stays on the **origin** settlement as an open rejection and also blocks completion. The target stop starts empty and gets its own visit.

Result: each peso has exactly one stop or rejection, on exactly one route.

**Receipt photo.** It **moves with the order**:
- `distri_app_stop_id` is rewritten to the new stop.
- `distri_forwarded_by_id` (the photographer, used for auto-credit at `acreditar.py:855`) and `distri_app_order_id` are kept.

Why it cannot be counted twice:
- Transfers never enter route cash (`_register_cash_payments` docstring).
- Crediting works per receipt card. It is one record, deduped by `wa_message_id`.

Why moving it is right:
- The receiver's promise is resolved by `_distri_resolve_from_app_photos(new_stop)`.
- Keeping the photo on the origin would orphan it through set-null. The receiver would then be charged for a "missing" receipt at expiry.

The creation warning lists the photos (count, amounts, state) and any open rejections with cash or amounts.

## 5. Late-stop tick

The ticks are set only by completion, and only on stops with `handoff_in_id`. Phone `load` events keep the existing `LOAD_LOCKED` rule. `_compute_load_color` and `orders_summary` then show the stop as loaded.

## 6. Phone

**Payload.** `_app_payload` and `_load_status_payload` get extra fields only when the flag is ON:
- `stop_hash`: the first 12 characters of a sha1 over sorted (stop id, frozen) pairs plus in-flight (handoff id, marks).
- `handoffs`: `[{id, role: give|receive, route_id, order, name, parcels, other, given, received}]`. The list is built per driver, across routes.

**Events.** `handoff_given` and `handoff_received` with payload `{handoff_id}`. They are added by `selection_add` on both `event_type` fields. The event's route must be the origin or target route of the user. A cancelled handoff raises `DiscardedEvent`.

**`app6.js`.**
- Polls `/reparto/api/load` every 30 s on any screen. When `stop_hash` differs, it calls `APP.download()`.
- Shows a «Pases» banner and a `#pases` view through a wrapped `view`/`homeHtml`, with the «Entregué» / «Recibí» buttons. These use `APP.enqueueRoute`.
- Shows a frozen notice through a wrapped `noticeHtml`.

**Registration.** Add `app6.js` to `ASSETS` (`controllers/reparto.py:59`) and to `views/reparto_app.xml`.

## 7. Back office

- Handoff list, form and search views, plus the menu Reparto › Pases de pedidos (authorizers).
- Form buttons: «Entregado en depósito» and «Recibido en depósito» (shown only for the depot side), «Completar», «Cancelar». The form shows `money_warning` as a non-blocking alert.
- «Pasar pedido» on the stop rows of the route form (`views/reparto.xml`). It is invisible unless the flag is ON, the route is `on_route`, and the stop is movable and not frozen.
- Stop list: frozen and «llegó por pase» decorations.

## 8. Auto-trip

`_distri_target_route(driver, order)`:
1. Look for the driver's routes of today (`kind=route`, draft or on_route) that do not hold the order. Prefer `on_route`.
2. If there is none, create one with the next trip: `next((t for t, _ in TRIPS if t > max_trip), None)`, the same expression as `planificacion.py:746`.
3. If `TRIPS` (`reparto.py:74`, only "1" and "2") is exhausted, raise a clear `UserError` at creation.

On cancel, an empty draft `target_route_created` route is deleted.

## 9. Flag `distri_pedido.pasar_pedido_enabled`

Default OFF. When OFF:
- create, marks and completion refuse or discard;
- payload keys are omitted;
- buttons are hidden through a computed `distri_handoff_on`.

The ON→OFF transition is hooked in `ir.config_parameter` create and write, following the `menus_sistemas.py:93` pattern. It cancels every in-flight handoff (`cancel_reason="flag off"`), clears `handoff_out_id`, and deletes empty auto-created routes. `done` handoffs are kept.

## 10. Slices (each ≤400 lines, chained)

| Slice | Content | Notes |
|---|---|---|
| S1 server core | model, stop fields, flag + hook, guards, freeze in sync, completion, auto-trip, cancel, security CSV, tests | Completion **refuses** stops with receipt photos until S4. Split point if it runs over: S1a model/freeze/cancel, S1b completion/auto-trip. |
| S2 back office | views, menu, «Pasar pedido», depot marks, money warning, decorations, tests | — |
| S3 phone | payload `stop_hash`/`handoffs`, mark events, `app6.js`, ASSETS + template, tests | — |
| S4 money | photo repoint, late receipt redirect, warning detail, no-double-count tests, lift the S1 refusal | — |

## File Changes

| File | Action |
|---|---|
| `models/pasar_pedido.py`, `models/pasar_pedido_sync.py` | Create |
| `views/pasar_pedido.xml`, `static/src/reparto/app6.js`, `tests/test_pasar_pedido*.py` | Create |
| `models/__init__.py`, `__manifest__.py`, `security/ir.model.access.csv`, `views/reparto.xml`, `views/reparto_app.xml`, `controllers/reparto.py` (ASSETS) | Modify |

## Testing Strategy

TransactionCase tests on distri_prueba, tag `distri_pasar_pedido`:
- guards;
- the freeze rejection message;
- completion for both stop states (id ordering, `_check_one_active_route`);
- auto-trip and trip exhaustion;
- flag OFF cancel;
- photo repoint, with settlement totals of both routes unchanged;
- `stop_hash` changes;
- `app6.js` present in `ASSETS`.

## Threat Matrix

N/A. There is no shell, subprocess, VCS/PR automation, or executable classification. There are no new HTTP routes: only payload fields and sync event types behind existing authentication.

## Migration / Rollout

The change is additive with no data migration. Each slice bumps the version from 19.0.1.129.59. The flag stays OFF until verified.

## Open Questions

- [ ] Should a dead giver or receiver phone have a screen override by an authorizer? v1: no, cancel and recreate.
- [ ] Should `TRIPS` gain "3" so a third auto-trip is possible? v1: raise an error.
