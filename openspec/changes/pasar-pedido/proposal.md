# Proposal: Pasar pedido (mid-route order handoff)

## Intent

When a route is already on the street, staff cannot move an order to another driver or to or from the depot. Today admins delete stops by hand. That leaves no audit trail, the phones go stale, and offline visits get rejected. We need a supported, authorized and double-verified handoff that keeps cash and settlement correct.

## Scope

### In Scope
- A `distri.route.handoff` record with states requested → authorized → given → received (done), plus cancelled.
- Authorization only by Administración, Sistemas (`base.group_system`) or Gerencia. Drivers never move orders alone.
- Origin and target can be any of driver→driver (direct, in the street), driver→depot and depot→driver.
- Movable stops: pending and not_delivered, mid-route, without closing the route. Other visited stops are refused.
- A non-blocking warning when the stop has a receipt photo or announced cash or transfer. Spec and design define how that money is settled.
- Marks: the giver taps «entregué» and the receiver taps «recibí» on the phone. The depot side is marked on screen by an authorizer.
- The stop moves only when both marks exist. The old stop is unlinked or retired before a new stop is created, so the new stop gets a higher id.
- The stop is frozen against visits while a handoff is in flight.
- If the receiver has no draft or on_route route today, the system creates their next trip.
- A late-stop rule lets a stop added after departure be load-ticked.
- Chatter on the order and on both routes.
- Feature flag `distri_pedido.pasar_pedido_enabled`, OFF by default.

### Out of Scope
- WhatsApp notices to the customer.
- A mandatory reason, transfer limits or a management report.
- Driver-initiated requests from the phone. Authorizers create the request in the first release.
- Push notifications.
- Moving delivered, paid or otherwise visited stops.
- Changing the pre-departure double load check.

## Capabilities

### New Capabilities
- `order-handoff`: the handoff lifecycle, authorization, double marks, stop move, freeze, auto-trip, money warning and settlement, audit, flag.

### Modified Capabilities
- None. `openspec/specs/` is empty. The changes to phone sync and to load control are specified inside `order-handoff`.

## Approach

We use exploration approach 2, a single handoff record, for two reasons:
- Q1 allows direct street handoffs, so a depot-mediated flow (approach 1) would add a step that does not happen physically.
- Q2 requires two independent marks, which map naturally to record states.

The approach reuses existing pieces:
- planning's unlink plus `_add_orders` move;
- the two-tick load pattern;
- `/reparto/api/load` (30 s poll), extended with in-flight handoffs and a stop-set hash so the phone downloads again;
- new JS registered in `ASSETS`.

Sync rejects a visit to a frozen stop with a clear message, and the stop stays on its origin route.

### Delivery slices (auto-chain, ≤400 lines each)
1. **Server core:** model, flag, groups, guards, freeze, completion (unlink before create, late stop, auto-trip), chatter, tests.
2. **Back office:** request and authorize actions, money warnings, depot marks on screen, late-stop load tick.
3. **Phone:** poll extension, «entregué»/«recibí» screens and sync events, frozen-stop display, ASSETS.
4. **Money attached:** receipt photo and announced payment follow the order or stay with the origin for settlement, per design. Tests.

## Affected Areas

| Area | Impact |
|------|--------|
| `models/` (new handoff model, reparto.py stop/route) | New/Modified |
| `controllers/reparto_sync.py`, `controllers/reparto.py` | Modified |
| `static/src/reparto/` (new app file) | New |
| `views/`, `security/` | New/Modified |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| An offline visit races the move | Med | Freeze plus a clear rejection. Completion re-checks for visits. |
| A not_delivered stop conflicts with `_check_one_active_route` | Med | Mark the origin stop handed and unloaded. Design confirms. |
| The phone is stale with no push | Med | Poll stop-set hash plus manual «Actualizar». |
| Late-stop rule weakens load control | Low | Allow it only on stops created by a handoff. |
| Money is double counted at settlement | Med | Slice 4 rules and tests. |
| A stale SW cache serves old JS | Low | Add the new JS to ASSETS. |

## Rollback Plan

Set `distri_pedido.pasar_pedido_enabled` to False. All actions, poll fields and phone screens are hidden, and in-flight handoffs are cancelled with the stop unfrozen. Each slice reverts on its own. The model is additive and has no data migration.

## Dependencies

- Business decisions in engram `sdd/pasar-pedido/decisions` (#1953).

## Success Criteria

- [ ] An authorized handoff completes only after both marks. The receiver's phone shows the stop within one poll or refresh, and the giver's phone no longer shows it.
- [ ] No handoff can be created without an authorizer, or on a visited (non not_delivered) stop.
- [ ] A visit to a frozen stop is rejected without losing data, and the stop stays on its origin.
- [ ] A receiver with no route gets a new trip automatically.
- [ ] Route totals and settlement stay correct with attached money.
- [ ] Tagged tests pass on distri_prueba. With the flag OFF, behavior is unchanged.
