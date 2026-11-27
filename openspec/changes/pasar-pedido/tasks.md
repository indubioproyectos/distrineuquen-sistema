# Tasks: Pasar pedido (with Q9: unlimited trips)

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | ~2,300 total; S0 ~190, S1a ~330, S1b ~220, S1c ~380, S2 ~350, S3 ~380, S4 ~300 |
| 400-line budget risk | High overall; Medium for S1c and S3 |
| Chained PRs recommended | Yes |
| Suggested split | S0 → S1a → S1b → S1c → S2 → S3 → S4 |
| Delivery strategy | auto-chain |
| Chain strategy | feature-branch-chain (tracker feat/pasar-pedido) |

Decision needed before apply: No
Chained PRs recommended: Yes
Chain strategy: feature-branch-chain
400-line budget risk: High

Design S1 forecasts ~930 lines, so it splits in three (not two): S1a, S1b, S1c. Each PR bases on the previous branch. Each slice bumps the manifest version; flag stays OFF.

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness | Rollback boundary |
|------|------|-----------|----------------------|-----------------|-------------------|
| S0 | trip Selection → Integer, no cap (Q9) | PR 1 (base tracker) | `--test-tags distri_trip_int` plus tags of test_v110/test_v113 | board «Nueva ruta» on distri_prueba | revert PR; pre-migrate is idempotent |
| S1a | handoff model, flag+hook, guards, cancel | PR 2 | `distri_pasar_pedido` | N/A (backend only, flag OFF) | models, csv, manifest |
| S1b | freeze + sync pre-check | PR 3 | `distri_pasar_pedido` | sync event replay via test | pasar_pedido_sync.py |
| S1c | completion + auto-trip | PR 4 | `distri_pasar_pedido` | complete a handoff on distri_prueba | completion/target-route methods |
| S2 | back office views, depot marks | PR 5 | `distri_pasar_pedido` | open form/menu on distri_prueba | views/pasar_pedido.xml |
| S3 | phone payload, events, app6.js | PR 6 | `distri_pasar_pedido` | node harness like tests/data/reparto_*.js | app6.js, payload keys |
| S4 | money: photo repoint, lift S1 refusal | PR 7 | `distri_pasar_pedido` | settlement totals check | repoint code |

Test command (cwd /srv/odoo-lab): see openspec/config.yaml, `--test-tags <tag>`, DB distri_prueba only.

## S0: Unlimited trips (Integer chosen over dynamic Selection: a Selection is a closed list that Odoo validates, so dynamic still needs a cap and sorts "10" before "2"; Integer sorts and compares numerically)

- [x] 0.1 RED: tests/test_trip_integer.py: trip 3 and 12 create; names «Viaje 12»; order trip,id sorts 2 before 10; next_trip = trip+1; trip 0 rejected; migrated "1"/"2" read as 1/2.
- [x] 0.2 RED: update tests test_v110_planificacion.py, test_v113_reparto.py ("2" → 2, `planning_create(trip=2)`, search domains).
- [x] 0.3 models/reparto.py:74,135: remove TRIPS; `trip = fields.Integer(default=1, required=True)`; SQL check trip >= 1.
- [x] 0.4 migrations/<next>/pre-migrate.py: `ALTER COLUMN trip TYPE integer USING NULLIF(trip,'')::integer`, default 1; mirror 19.0.1.25.0 pre-migrate.
- [x] 0.5 models/planificacion.py:50,293,595,746: drop TRIPS import; `planning_create` coerces int, rejects <1; `next_trip = (self.trip or 1) + 1`; drop `trips` key.
- [x] 0.6 controllers/rutas.py:159 `int(form.get("trip") or 1)`; views/rutas_app.xml:52 select → number input min 1; rutas.js:227,252 pass the value.
- [x] 0.7 Review readers (no code change expected): reparto.py:244,443,477; despacho.py:369,399; reparto_v2.py; views reparto.xml, deposito.xml; app*.js `h(S.route.trip)` render ints.
- [x] 0.8 Run S0 and v110/v113 tags; bump version.

## S1a: Model core

- [ ] 1.1 RED: guards (roles, flag OFF, route/stop state, depot→depot, same driver, duplicate in flight, target already holds order), cancel, ON→OFF hook.
- [ ] 1.2 models/pasar_pedido.py, security CSV, __init__, manifest: fields, UniqueIndex, create() guards, `cancel`.
- [ ] 1.3 Stop fields `handoff_out_id`, `handoff_in_id`, `handoff_frozen`; flag helper and ir.config_parameter hook.
- [ ] 1.4 Target-route resolution at creation (prefer on_route, else new route with next trip, never an error for trips).

## S1b: Freeze

- [ ] 2.1 RED: visit/parcel on frozen → FROZEN rejection; handed → HANDED; receipt/load/arrive behaviors; `_apply_close` refused with in-flight handoff.
- [ ] 2.2 models/pasar_pedido_sync.py `_apply()` pre-check; `_apply_close` guard.

## S1c: Completion

- [ ] 3.1 RED: both-order marks; pending+driver unlink; pending+depot leave-at-depot; not_delivered unloaded; late stop ticks and id ordering; `_check_one_active_route`; cash/rejection blocks; refuses receipt photos.
- [ ] 3.2 `_distri_complete()` in savepoint, marks, chatter; empty auto-created route cleanup.

## S2 Back office / S3 Phone / S4 Money

- [ ] 4.1 RED then GREEN S2: views, menu, «Pasar pedido», depot buttons, money alert, decorations.
- [ ] 5.1 RED then GREEN S3: stop_hash, handoffs payload, events, app6.js, ASSETS + template.
- [ ] 6.1 RED then GREEN S4: photo repoint, late receipt redirect, no-double-count; lift S1c refusal.
- [ ] 7.1 Amend design.md §8 and Open Questions (trip cap removed, no exhaustion error).
