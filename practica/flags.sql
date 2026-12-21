-- Feature flags of distri_pedido ON in the practice database distri_practica,
-- so the staff practices what production is about to get (owner, 25/11/2026).
-- Applied by actualizar.sh and reiniciar.sh --renovar-golden at the end of the
-- golden build/update (after sanitizar.sql and verificar.sh), so they live in
-- the golden copy and every nightly reset keeps them. Idempotent.
-- Same keys/values as scripts/correcciones/v129_2[7-9]_activar_*.sh,
-- v129_30_activar_nueva_venta.sh and v129_31_activar_verificacion.sh
-- (the «Deudores varios» account of caja_v2 is created by sembrar.py).
--   psql -d distri_practica -f flags.sql
\set ON_ERROR_STOP on
BEGIN;
DO $$ BEGIN
  IF current_database() <> 'distri_practica' THEN RAISE EXCEPTION 'flags.sql: wrong database %', current_database(); END IF;
  IF coalesce((SELECT value FROM ir_config_parameter WHERE key = 'distri_practica.activo'), '') <> '1' THEN
    RAISE EXCEPTION 'flags.sql: not a practice database';
  END IF;
END $$;

-- Two kinds of keys (C4, 14/12/2026):
--  * keys no module data file defines (checked against distri_pedido
--    19.0.1.129.116 data/*.xml): INSERT ... ON CONFLICT, as always;
--  * keys a data file defines with an XML id (data/parametros.xml,
--    noupdate): UPDATE only. Inserting them on a version that does not ship
--    them yet leaves rows without XML id, and the later `-u distri_pedido`
--    then fails on the unique key of ir_config_parameter. With UPDATE nothing
--    happens until the version that brings them; actualizar.sh runs this file
--    again right after that `-u`. Today: distri_pedido.preasignacion,
--    preasignacion_pausa, preasignacion_fiorino. Any new key here: grep the
--    module's data/ first and pick the right kind.
INSERT INTO ir_config_parameter (key, value, create_uid, write_uid, create_date, write_date)
SELECT k, '1', 1, 1, now() AT TIME ZONE 'utc', now() AT TIME ZONE 'utc'
FROM unnest(ARRAY['distri_pedido.caja_v2', 'distri_pedido.reparto_v2',
                  'distri_pedido.reparto_v2_exento_cc', 'distri_pedido.ui_v2',
                  'distri_pedido.nueva_venta', 'distri_pedido.verificacion_v2',
                  'distri_pedido.venta_flexible', 'distri_pedido.armado_zonas']) AS k
ON CONFLICT (key) DO UPDATE SET value = '1', write_date = now() AT TIME ZONE 'utc';

-- the verification cut (models/verificacion.py PARAM_SINCE, a UTC datetime):
-- only when empty, like v129_31_activar_verificacion.sh
INSERT INTO ir_config_parameter (key, value, create_uid, write_uid, create_date, write_date)
VALUES ('distri_pedido.verificacion_v2_desde',
        to_char(now() AT TIME ZONE 'utc', 'YYYY-MM-DD HH24:MI:SS'), 1, 1,
        now() AT TIME ZONE 'utc', now() AT TIME ZONE 'utc')
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, write_date = EXCLUDED.write_date
WHERE coalesce(ir_config_parameter.value, '') = '';

-- 19.0.1.129.36: «Facturación directa de servicios» for the logins of
-- scripts/correcciones/v129_36_facturacion_directa.sh (admin, denis, gonzalo,
-- archived ones too). Here so the golden copy keeps it and every nightly
-- reset too (before 19.0.1.129.37 the script ran after the golden was
-- written). Idempotent; nothing when the group does not exist yet.
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, u.id
FROM ir_model_data d
JOIN res_users u ON u.login IN ('admin', 'denis', 'gonzalo')
WHERE d.module = 'distri_pedido' AND d.name = 'grupo_facturacion_directa' AND d.model = 'res.groups'
ON CONFLICT DO NOTHING;
-- venta-flexible (19.0.1.129.61+): «Ventas: edición total» for admin, denis,
-- gonzalo and the practice administration user. Nothing when the group does
-- not exist yet (older versions).
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, u.id
FROM ir_model_data d
JOIN res_users u ON u.login IN ('admin', 'denis', 'gonzalo', 'practica.administracion',
                               'practica.gerencia')
WHERE d.module = 'distri_pedido' AND d.name = 'grupo_venta_edicion_total' AND d.model = 'res.groups'
ON CONFLICT DO NOTHING;
-- 30/11/2026 (owner): the practice gerencia user mirrors Gonzalo in prod:
-- «Listas y accesos de distribuidores» and «Facturación directa» too.
INSERT INTO res_groups_users_rel (gid, uid)
SELECT d.res_id, u.id
FROM ir_model_data d
JOIN res_users u ON u.login = 'practica.gerencia'
WHERE d.module = 'distri_pedido' AND d.model = 'res.groups'
  AND d.name IN ('grupo_listas_accesos', 'grupo_facturacion_directa')
ON CONFLICT DO NOTHING;
-- 19.0.1.129.115: the automatic pre-assignment ON and unpaused, and the
-- practice driver 2 drives «the Fiorino» (production: Simón, the default).
-- Only these values: every other preasignacion_* number keeps its default.
-- UPDATE only (see the top): data/parametros.xml creates the three rows.
UPDATE ir_config_parameter p SET value = v.value, write_date = now() AT TIME ZONE 'utc'
FROM (VALUES ('distri_pedido.preasignacion', '1'),
             ('distri_pedido.preasignacion_pausa', '0'),
             ('distri_pedido.preasignacion_fiorino', 'simon,practica.repartidor2')) AS v(key, value)
WHERE p.key = v.key;
COMMIT;

SELECT key, value FROM ir_config_parameter
WHERE key IN ('distri_pedido.caja_v2', 'distri_pedido.reparto_v2', 'distri_pedido.reparto_v2_exento_cc',
              'distri_pedido.ui_v2', 'distri_pedido.nueva_venta', 'distri_pedido.verificacion_v2',
              'distri_pedido.verificacion_v2_desde', 'distri_pedido.preasignacion',
              'distri_pedido.preasignacion_pausa', 'distri_pedido.preasignacion_fiorino')
ORDER BY key;

SELECT 'facturacion_directa', string_agg(u.login, ',' ORDER BY u.login)
FROM res_groups_users_rel r
JOIN res_users u ON u.id = r.uid
JOIN ir_model_data d ON d.res_id = r.gid AND d.model = 'res.groups'
 AND d.module = 'distri_pedido' AND d.name = 'grupo_facturacion_directa';
