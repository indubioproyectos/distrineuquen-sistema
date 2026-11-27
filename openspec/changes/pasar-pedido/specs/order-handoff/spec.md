# Order Handoff Specification

Capability: `order-handoff` (new). Change: `pasar-pedido`.

Key words MUST, MUST NOT, SHOULD and MAY are used as in RFC 2119.

## Glossary

- **Handoff**: a `distri.route.handoff` record moving one order's stop from an origin to a target.
- **Party**: origin or target. Each is either a driver's route or the depot.
- **Authorizer**: a user in Administración, Sistemas (`base.group_system`) or Gerencia.
- **Giver / Receiver**: the driver on the origin / target side. The depot side is marked by an authorizer on screen.
- **In flight**: a handoff in state `authorized` or `given`.
- **Eligible stop**: a stop in state `pending` or `not_delivered`.

## Purpose

Let authorized staff move an order between drivers, or between a driver and the depot, while a route is on the street. The move is audited and double-verified. The phones stay consistent.

## Requirements

### R1. States

- R1.1 A handoff MUST have exactly one of these states: `authorized`, `given`, `done`, `cancelled`.
- R1.2 Creation by an authorizer MUST also authorize in the same step (Q8). The state `requested` MUST NOT be observable in v1.
- R1.3 Allowed transitions are `authorized` → `given` → `done`, and `authorized` or `given` → `cancelled`. Any other transition MUST be refused.
- R1.4 `done` and `cancelled` are terminal.

### R2. Who may act

- R2.1 Only an authorizer MAY create a handoff. A non-authorizer MUST be refused, including drivers and cashiers, from the UI and from direct model calls.
- R2.2 Driver-initiated requests from the phone are out of scope. The phone MUST NOT offer a way to create one.
- R2.3 A driver MUST NOT move an order alone under any combination of roles.
- R2.4 «Entregué» MAY be marked only by the driver who owns the origin route. «Recibí» MAY be marked only by the driver who owns the target route.
- R2.5 When a party is the depot, its mark MUST be made on screen by an authorizer. A driver MUST NOT mark for the depot.
- R2.6 The authorizer who created the handoff MAY also give the depot mark. No separate-person rule applies (Q0–Q8 decisions).

### R3. Parties and direction

- R3.1 Supported directions are driver→driver (direct, in the street), driver→depot and depot→driver.
- R3.2 Origin and target MUST NOT be the same party. This MUST be refused.
- R3.3 Depot→depot is not a handoff and MUST be refused.
- R3.4 The depot MUST be shown as a party with an explicit on-screen mark, for example the label «Depósito», on the handoff form and list. It MUST be visually distinct from a driver, in both origin and target positions.
- R3.5 The giver or receiver driver MUST be able to identify, on the phone, that the other party is the depot.

### R4. Eligible stops

- R4.1 A handoff MAY be created only for a stop in state `pending` or `not_delivered`. The origin route MUST be `on_route` for a driver origin.
- R4.2 A stop in any other state (paid, not_paid, already_paid, dispatched, delivered) MUST be refused with a clear message.
- R4.3 A stop already in an in-flight handoff MUST be refused for a second handoff.
- R4.4 A stop on a `closed` or `settled` route MUST be refused.
- R4.5 A stop with a recorded visit MUST be refused, even if its state still reads pending. Visit data exists only for visited stops and MUST NOT be moved.
- R4.6 Creating a handoff MUST NOT close, depart or otherwise change the state of the origin or target route.
- R4.7 For a depot origin, the order MUST be free at the depot, meaning on no active stop. For a depot target, the origin stop MUST end up retired, and the order becomes free at the depot.
- R4.8 For a driver target, the target route MAY be `draft` or `on_route`. A target route that is closed or settled MUST be refused.

### R5. Money warning

- R5.1 On creation, if the stop has a receipt photo, or announced cash or transfer, the authorizer MUST see a prominent warning before confirming. The warning MUST state what is attached.
- R5.2 The warning MUST NOT block creation (Q4). The authorizer MUST be able to confirm after seeing it.
- R5.3 The warning MUST be shown again on the handoff form while the handoff is in flight, for any authorizer opening it.
- R5.4 The attachment found at creation MUST be recorded on the handoff, and in the chatter (R12), so settlement can be reconciled later.
- R5.5 Open point for design: the settlement mechanics for attached money. The spec only fixes the observable outcome:
  - Route totals and settlement MUST stay correct after the move.
  - The same money MUST NOT be counted on both routes.
  - The same money MUST NOT be lost from both routes.
  - The receipt photo MUST remain retrievable for the order after the move.

### R6. Auto-created next trip

- R6.1 When the receiver is a driver with no `draft` or `on_route` route of kind `route` for today, the system MUST create their next trip automatically (Q5). It MUST be kind `route`, dated today, with the next trip number.
- R6.2 The trip MUST be created when the handoff completes, not when it is created or authorized. If the handoff is cancelled, no trip MUST be created.
- R6.3 When the receiver already has a `draft` or `on_route` route today, that route MUST be used, and no new trip MUST be created.
- R6.4 The new stop MUST be added to the receiver's route chosen above.
- R6.5 The auto-created trip MUST be recorded in the chatter on the order and on the new route.

### R7. Marks and completion

- R7.1 «Entregué» MUST be accepted only in state `authorized`. It MUST move the handoff to `given`.
- R7.2 «Recibí» MUST be accepted only in state `given`. It MUST complete the handoff.
- R7.3 Depot marks follow R2.5 and the same order: a depot giver marks «entregué», a depot receiver marks «recibí».
- R7.4 Each mark MUST record who marked it and when.
- R7.5 A handoff MUST NOT complete unless both marks exist.
- R7.6 A repeated mark (a replay of the same event, for example an offline resend) MUST be idempotent and MUST NOT error or double apply.
- R7.7 On completion the stop MUST move as follows:
  - The origin stop MUST be removed from the origin route before the target stop is created.
  - A new stop MUST be created on the target route. It MUST have a higher id than any previous stop of that order, so the order's delivery state and route status follow the new stop.
  - A new stop MUST NOT reuse the old stop's id.
  - A new stop MUST start unloaded and without visit data.
- R7.8 For a driver target, the new stop MUST appear on the receiver's phone on its next poll or manual refresh, and MUST be absent from the giver's phone after the same.
- R7.9 For a depot target, no new stop is created. The order MUST become free at the depot and MUST be eligible for planning again.
- R7.10 Completion MUST be atomic. On any failure the stop MUST remain on its origin route, the handoff MUST NOT be `done`, and the failure MUST be shown to the authorizer.
- R7.11 Completion MUST re-check, at that moment, that the origin stop is still eligible (R4). A stop that gained a visit since creation MUST cause the completion to fail per R7.10.
- R7.12 Totals (stop count, parcel count, expected cash) on both routes MUST be correct after completion. A pending stop carries no cash.

### R8. Load control for the moved stop

- R8.1 A stop created by a handoff on an `on_route` route MUST be load-tickable by the receiver after departure. This is the late-stop rule.
- R8.2 The late-stop rule MUST apply only to stops created by a handoff. Stops added by any other means after departure MUST keep the current rule.
- R8.3 The pre-departure double load check on a `draft` route MUST be unchanged.
- R8.4 Until ticked, the late stop MUST NOT cause the route to be reported as a load fault that blocks anything the route could do before the handoff.

### R9. Freeze while in flight

- R9.1 While a handoff is in flight, the stop MUST be frozen against visits. Delivery, no-delivery, payment, receipt code and any other visit event MUST be refused, from the phone and the back office.
- R9.2 The refusal MUST state that the order is being passed to another driver or the depot.
- R9.3 The frozen stop MUST stay visible on the origin route phone with a frozen marker, so the giver can mark «entregué».
- R9.4 The freeze MUST begin when the handoff is created (state `authorized`) and MUST end on `done` or `cancelled`.
- R9.5 After `cancelled`, the stop MUST be unfrozen and fully usable on its origin route.
- R9.6 A frozen stop MUST NOT block closing the origin route when it counts as pending. Design decides the observable rule, which MUST NOT let a route close while a handoff is in flight.

### R10. Offline phone race

- R10.1 If a phone event arrives for a stop that is frozen, the server MUST reject it with a clear message that names the handoff.
- R10.2 The same applies if the event was created offline before the handoff existed, and arrives after the handoff was created.
- R10.3 A rejected event MUST NOT lose data. The rejection MUST be recorded so the authorizer can see it. The visit payload MUST NOT be applied to the order or to any route total.
- R10.4 After a rejection, the stop MUST stay on its origin route unchanged.
- R10.5 An event for a stop that was already moved (handoff `done`) MUST be rejected with a message that the stop moved. It MUST NOT be applied to the new stop.
- R10.6 The rejection MUST be visible on the giver's phone after its next sync. The phone MUST show the user why the visit was not accepted.
- R10.7 The rejection MUST NOT block cancelling the route or settlement for events that carry no money.
- R10.8 Open point for design: how a rejected event that carries money (cash, transfer, receipt photo) is resolved. The spec only requires that money MUST NOT be lost silently.

### R11. Cancellation

- R11.1 An authorizer MAY cancel a handoff in state `authorized` or `given`. Cancelling `done` MUST be refused.
- R11.2 A giver or receiver driver MUST NOT cancel.
- R11.3 Cancellation MUST unfreeze the stop (R9.5) and leave it on its origin route.
- R11.4 Cancellation after «entregué» MUST clear nothing from the audit. The marks MUST remain recorded on the cancelled handoff.
- R11.5 After cancellation, both phones MUST stop showing the pending mark action. The receiver MUST NOT see the stop.
- R11.6 A new handoff for the same stop MAY be created after cancellation.
- R11.7 The cancelling user and time MUST be recorded and posted per R12.

### R12. Chatter audit

- R12.1 Each of these MUST post a message: creation (with authorization), «entregué», «recibí», completion, cancellation, and an auto-created trip.
- R12.2 Messages MUST be posted on the order, on the origin route (if it is a driver) and on the target route (if it is a driver).
- R12.3 Each message MUST name the actor, the origin, the target, the order and the time.
- R12.4 A creation message MUST include the money attachment found (R5.4).
- R12.5 Chatter MUST be the audit. No mandatory reason, no transfer limit and no report or listing view is required (Q7).
- R12.6 The customer MUST NOT be notified by WhatsApp or any other channel (Q6).

### R13. Phone behaviour

- R13.1 The giver's phone MUST show a handoff in state `authorized` with a clear «entregué» action, and the receiver's phone MUST show a handoff in state `given` with a clear «recibí» action.
- R13.2 The receiver MAY see the incoming handoff as soon as it exists, but MUST NOT see the stop as part of its route before completion.
- R13.3 The phone MUST detect in-flight handoffs and changes in the route's stop set through the existing 30 s poll, and through the manual «Actualizar».
- R13.4 The phone MUST re-download the route when the stop set changed.
- R13.5 Local data for a stop that vanished (visits, load ticks) MUST NOT remain visible or be re-sent.
- R13.6 The new phone code MUST be delivered through the existing asset versioning, so a stale cached app is replaced.

### R14. Feature flag

- R14.1 The flag `distri_pedido.pasar_pedido_enabled` MUST default to OFF.
- R14.2 With the flag OFF:
  - No handoff action, menu, button, form or phone screen MUST be visible.
  - Creating a handoff by any path MUST be refused.
  - The poll MUST NOT include handoff fields.
  - Existing flows (sync, load control, planning, depot leave) MUST behave exactly as before this change.
  - The late-stop rule MUST be inactive.
- R14.3 Turning the flag OFF while handoffs are in flight MUST cancel them (R11), unfreeze the stops and leave every stop on its origin route.
- R14.4 Turning the flag OFF MUST NOT delete completed or cancelled handoffs. History MUST remain readable by authorizers.
- R14.5 Turning the flag ON requires no data migration.

## Scenarios

### S1. Authorizer creates and authorizes in one step (R1, R2)
- Given the flag is ON and Denis (Administración) is logged in
- And driver A has an `on_route` route with a pending stop
- When Denis creates a handoff from A to driver B for that stop
- Then the handoff is `authorized` immediately
- And the stop is frozen

### S2. Non-authorizer refused (R2.1, R2.3)
- Given a driver, or a cashier without an authorizer group
- When they try to create a handoff, from the UI or by a direct call
- Then it is refused and no record exists

### S3. Wrong person marks (R2.4)
- Given an `authorized` handoff from A to B
- When driver C taps «entregué»
- Then it is refused and the state is unchanged

### S4. Driver to driver complete flow (R7)
- Given an `authorized` handoff from A to B
- When A marks «entregué» then B marks «recibí»
- Then the handoff is `done`
- And the old stop is gone from A's route
- And a new stop with a higher id exists on B's route, unloaded
- And A's phone no longer shows the stop after its next poll
- And B's phone shows it after its next poll or refresh

### S5. Marks out of order (R7.1, R7.2)
- Given an `authorized` handoff
- When the receiver taps «recibí» before «entregué»
- Then it is refused and the state stays `authorized`

### S6. Replayed mark (R7.6)
- Given a `given` handoff
- When A's «entregué» event is delivered a second time
- Then no error occurs and nothing changes

### S7. Depot as origin (R3, R4.7, R7)
- Given an order free at the depot
- When an authorizer creates a handoff depot→B
- Then the form marks the origin with the «Depósito» label
- And the authorizer gives the depot «entregué» on screen
- And B marks «recibí»
- Then the new stop exists on B's route

### S8. Depot as target (R3, R7.9)
- Given A has a pending stop
- When an authorizer creates A→depot, A marks «entregué» and the authorizer gives the depot «recibí»
- Then the stop is gone from A's route
- And the order is free at the depot
- And the target mark showed the «Depósito» label

### S9. Driver cannot mark for the depot (R2.5)
- Given a handoff with the depot as target
- When a driver tries the depot mark
- Then it is refused

### S10. Same party (R3.2, R3.3)
- When an authorizer creates a handoff from A to A, or from depot to depot
- Then it is refused

### S11. Eligible stops (R4)
- Given stops in states pending and not_delivered on an `on_route` route
- When handoffs are created for each
- Then both succeed

### S12. Ineligible stop (R4.2, R4.5)
- Given a stop that is paid, not_paid, already_paid or dispatched, or a pending stop that has a recorded visit
- When a handoff is created
- Then it is refused with a clear message

### S13. Route is not closed (R4.4, R4.6)
- Given an `on_route` origin
- When a handoff is created and completed
- Then the route stays `on_route`
- And a stop on a `closed` or `settled` route is refused

### S14. Second handoff on same stop (R4.3)
- Given an in-flight handoff on a stop
- When another is created for it
- Then it is refused

### S15. Money warning (R5)
- Given a pending stop with a receipt photo, or announced cash or transfer
- When the authorizer starts the handoff
- Then a prominent warning states what is attached
- And the authorizer can still confirm
- And the creation chatter message lists the attachment

### S16. Warning also in flight (R5.3)
- Given an in-flight handoff on such a stop
- When an authorizer opens it
- Then the warning is shown again

### S17. Settlement stays correct (R5.5, R7.12)
- Given a stop with attached money was handed off and completed
- When both routes are settled
- Then the money is counted exactly once overall, and the receipt photo remains retrievable for the order
- (The mechanics are left to design.)

### S18. Auto-created next trip (R6)
- Given driver B has no `draft` or `on_route` route today
- When the handoff A→B completes
- Then a route of kind `route`, dated today, with the next trip number is created for B
- And the new stop is on it
- And the chatter records the trip creation

### S19. No trip on cancel (R6.2)
- Given the same B without a route
- When the handoff is cancelled before completion
- Then no trip is created for B

### S20. Receiver has a route (R6.3)
- Given B already has a `draft` route today
- When the handoff completes
- Then the stop goes on that route and no new trip is created

### S21. Late stop load tick (R8)
- Given a stop created by a handoff on B's `on_route` route
- When B ticks it as loaded on the phone
- Then the tick is accepted
- And a stop added to an `on_route` route by any other means still cannot be ticked
- And pre-departure load checks on a `draft` route are unchanged

### S22. Freeze online (R9)
- Given an in-flight handoff on a stop
- When A tries to deliver or pay it
- Then it is refused with a message naming the handoff
- And the stop is shown with a frozen marker on A's phone

### S23. Offline phone race (R10)
- Given A's phone is offline and A delivers the stop there
- And meanwhile an authorizer creates a handoff for that stop
- When A's phone syncs
- Then the visit event is rejected with a message that the order is being passed
- And no data is applied to the order or totals
- And the rejection is recorded and shown to A
- And the stop stays on A's route

### S24. Event after the move (R10.5)
- Given a handoff completed and the stop moved to B
- When a stale event from A arrives for the old stop
- Then it is rejected with a message that the stop moved
- And it is not applied to B's stop

### S25. Completion re-check (R7.11)
- Given a `given` handoff whose origin stop gained a visit in the meantime
- When «recibí» is marked
- Then completion fails, the stop remains on the origin route, and the authorizer sees why

### S26. Cancellation (R11)
- Given a `given` handoff
- When an authorizer cancels
- Then the stop is unfrozen on A's route and A can deliver it
- And B never sees it on the route
- And the marks stay recorded on the cancelled handoff
- And a driver trying to cancel is refused

### S27. Cancel done (R11.1)
- Given a `done` handoff
- When an authorizer cancels
- Then it is refused

### S28. Chatter audit (R12)
- Given a full A→B handoff
- Then the order, A's route and B's route each have messages for creation, «entregué», «recibí» and completion
- And each names the actor, origin, target and time
- And the customer receives no notification

### S29. Cancel chatter (R12.1)
- When a handoff is cancelled
- Then messages are posted on the order and on both driver routes naming the canceller

### S30. Flag OFF (R14.1, R14.2)
- Given the flag is OFF (the default)
- Then no handoff UI is visible to authorizers or on the phone
- And creating one by any path is refused
- And sync, planning, depot leave and load control behave as before

### S31. Flag turned OFF mid-flight (R14.3, R14.4)
- Given an in-flight handoff
- When an administrator sets the flag to OFF
- Then it is cancelled, the stop is unfrozen and still on its origin route
- And completed and cancelled handoffs remain readable

### S32. Stale phone (R13)
- Given A's phone is on the visit screen when a handoff completes
- When the 30 s poll runs
- Then A's phone detects the changed stop set and refreshes, or the manual «Actualizar» does
- And no orphan visit data for the vanished stop is shown or resent

## Out of scope

- WhatsApp notices to the customer.
- A mandatory reason, transfer limits, and a management report or listing.
- Driver-initiated requests from the phone (v1).
- Push notifications.
- Moving delivered, paid or otherwise visited stops.
- Changing the pre-departure double load check.
- The settlement mechanics for attached money (design, see R5.5 and R10.8).

## Open points for design

1. Settlement mechanics for attached money, R5.5 and R10.8.
2. How an in-flight handoff interacts with closing the origin route, R9.6.
3. How the origin not_delivered stop is retired without breaking the one-active-route constraint.
4. How the freeze is acknowledged to the phone and carried in the poll, R13.3.
