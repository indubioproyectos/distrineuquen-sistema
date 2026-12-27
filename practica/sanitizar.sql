-- Sanitize the practice copy distri_practica (practica.distrineuquen.com).
-- Idempotent: running it twice gives the same result.
--   psql -v base_url=https://practica.distrineuquen.com -d distri_practica -f sanitizar.sql
-- Run by reiniciar.sh --renovar-golden inside the PRACTICE Postgres
-- (container odoo-practica-db). It refuses any other database, and refuses
-- to run in a cluster that also holds the production database distri_lab.
--
-- Kept real (owner OK): balances, invoices, payments, products and prices.
-- Replaced: every customer's name, phones, e-mails, CUIT/DNI, address, notes,
-- images, coordinates, WhatsApp numbers; staff users archived without
-- password; every token/secret; outgoing mail; crons (but the pre-assignment
-- one); chat contents. Customers' location points: shuffled and moved.
\set ON_ERROR_STOP on

DO $$ BEGIN
  IF current_database() <> 'distri_practica' THEN
    RAISE EXCEPTION 'sanitizar.sql only runs on distri_practica (got %)', current_database();
  END IF;
  IF EXISTS (SELECT 1 FROM pg_database WHERE datname = 'distri_lab') THEN
    RAISE EXCEPTION 'refusing: this Postgres also holds distri_lab (production)';
  END IF;
END $$;

\if :{?base_url}
\else
  \set base_url https://practica.distrineuquen.com
\endif

BEGIN;

-- ------------------------------------------------------------- helpers
CREATE OR REPLACE FUNCTION pg_temp.cuit(base text) RETURNS text LANGUAGE plpgsql IMMUTABLE AS $f$
DECLARE w int[] := '{5,4,3,2,7,6,5,4,3,2}'; s int := 0; i int; r int;
BEGIN
  FOR i IN 1..10 LOOP s := s + substr(base, i, 1)::int * w[i]; END LOOP;
  r := 11 - (s % 11);
  RETURN base || CASE WHEN r = 11 THEN '0' WHEN r = 10 THEN '9' ELSE r::text END;
END $f$;

-- ------------------------------------------------------------- customers
-- Every contact except: the company itself, internal users (staff), and the
-- technical contacts created by modules (they have an XML id: public user,
-- OdooBot, «Pedidos web», generic contacts...).
DROP TABLE IF EXISTS pg_temp.anon;
DROP TABLE IF EXISTS pg_temp.orig_names;
CREATE TEMP TABLE anon AS
SELECT p.id,
       row_number() OVER (ORDER BY p.id) AS n,
       upper(substring(p.name FROM '^\s*(ZC|C|X|Y|Z|W|S)\s*-')) AS pref,
       coalesce(nullif(trim(p.city), ''), 'Neuquén') AS town,
       lower(trim(regexp_replace(p.name, '^\s*(ZC|C|X|Y|Z|W|S)\s*-\s*', '', 'i'))) AS orig,
       CASE WHEN p.street ~ '\d' THEN lower(trim(p.street)) END AS orig_street
FROM res_partner p
WHERE p.id NOT IN (SELECT partner_id FROM res_company WHERE partner_id IS NOT NULL)
  AND p.id NOT IN (SELECT partner_id FROM res_users WHERE share IS NOT TRUE AND partner_id IS NOT NULL)
  AND p.id NOT IN (SELECT res_id FROM ir_model_data
                   WHERE model = 'res.partner' AND module NOT IN ('__export__', '__import__'))
  AND p.distri_generic_kind IS NULL;

-- fake phones start at 555-5000: the module's tests type 555-0101, 555-0142…
-- and a customer holding the same number changes what they find
UPDATE res_partner p SET
  name = CASE WHEN a.pref IS NOT NULL THEN a.pref || '-Cliente ' || lpad(a.n::text, 4, '0')
              ELSE 'Cliente ' || lpad(a.n::text, 4, '0') || ' - ' || a.town END,
  email = NULL, email_normalized = NULL,
  phone = CASE WHEN p.phone IS NULL OR p.phone = '' THEN NULL ELSE '299 555-' || (5000 + a.n) END,
  phone_sanitized = CASE WHEN p.phone IS NULL OR p.phone = '' THEN NULL ELSE '+549299555' || (5000 + a.n) END,
  distri_whatsapp = CASE WHEN p.distri_whatsapp IS NULL OR p.distri_whatsapp = '' THEN NULL
                         ELSE '549299555' || (5000 + a.n) END,
  vat = CASE WHEN p.vat IS NULL OR p.vat = '' THEN NULL
             WHEN regexp_replace(p.vat, '\D', '', 'g') ~ '^\d{11}$'
               THEN pg_temp.cuit('20' || lpad((90000000 + a.n)::text, 8, '0'))
             ELSE (90000000 + a.n)::text END,
  street = CASE WHEN p.street IS NULL OR p.street = '' THEN NULL ELSE 'Calle de Práctica ' || (100 + a.n) END,
  street2 = NULL, company_registry = NULL, website = NULL, function = NULL, comment = NULL,
  company_name = NULL, barcode = NULL, l10n_ar_gross_income_number = NULL,
  distri_driver_note = NULL, distri_alta_contacto = NULL, distri_provisorio_nota = NULL,
  distri_uncollectible_note = NULL, picking_warn_msg = NULL, sale_warn_msg = NULL,
  purchase_warn_msg = NULL, peppol_endpoint = NULL, global_location_number = NULL,
  partner_latitude = NULL, partner_longitude = NULL,
  distri_customer_latitude = NULL, distri_customer_longitude = NULL
FROM anon a WHERE a.id = p.id;

-- stored display fields derived from the name
UPDATE res_partner p SET complete_name = p.name FROM anon a WHERE a.id = p.id AND p.parent_id IS NULL;
UPDATE res_partner p SET complete_name = par.name || ', ' || p.name
FROM anon a, res_partner par WHERE a.id = p.id AND par.id = p.parent_id;
UPDATE res_partner p SET commercial_company_name = CASE WHEN c.is_company THEN c.name ELSE NULL END
FROM anon a, res_partner c WHERE a.id = p.id AND c.id = coalesce(p.commercial_partner_id, p.id);

-- free text that quotes customers' names (amounts and links untouched).
-- `orig` are the names before this run; on a second run they are the
-- anonymized ones, so it stays idempotent.
CREATE TEMP TABLE orig_names AS SELECT DISTINCT orig FROM anon WHERE length(orig) >= 8;
-- names and street addresses: a typed product line may carry either
DROP TABLE IF EXISTS pg_temp.orig_texts;
CREATE TEMP TABLE orig_texts AS SELECT orig AS val FROM orig_names
  UNION SELECT orig_street FROM anon WHERE length(orig_street) >= 8;
UPDATE account_payment SET memo = 'Pago ' || id WHERE memo IS NOT NULL AND memo <> 'Pago ' || id;
UPDATE account_move SET ref = NULL WHERE ref IS NOT NULL AND move_type = 'entry';
UPDATE account_move m SET ref = 'Ref. ' || m.id WHERE m.ref IS NOT NULL
  AND EXISTS (SELECT 1 FROM orig_names o WHERE position(o.orig IN lower(m.ref)) > 0);
UPDATE account_move_line l SET ref = m.ref FROM account_move m
  WHERE m.id = l.move_id AND l.ref IS DISTINCT FROM m.ref;
-- journal entries and credit notes carry typed labels (payer, reason): generic
UPDATE account_move_line l SET name = 'Movimiento ' || m.name FROM account_move m
  WHERE m.id = l.move_id AND m.move_type = 'entry' AND l.name IS DISTINCT FROM 'Movimiento ' || m.name;
UPDATE account_move_line l SET name = 'Nota de crédito (texto borrado en práctica)' FROM account_move m
  WHERE m.id = l.move_id AND m.move_type = 'out_refund' AND l.display_type = 'product';
UPDATE account_move_line l SET name = 'Movimiento (texto borrado en práctica)' WHERE l.name IS NOT NULL
  AND EXISTS (SELECT 1 FROM orig_names o WHERE position(o.orig IN lower(l.name)) > 0);
UPDATE distri_cuenta_movimiento m SET concepto = 'Movimiento (texto borrado en práctica)'
  WHERE m.concepto IS NOT NULL
  AND EXISTS (SELECT 1 FROM orig_names o WHERE position(o.orig IN lower(m.concepto)) > 0);
-- 19.0.1.129.127: «Detalle» copied from the Online invoice notes. Many start with
-- the AgilPedido greeting (real name and delivery address): keep only product
-- lines («N x …») and totals; any other line becomes a placeholder, and so does
-- a product line that quotes a customer's name or address (26/12/2026).
DO $$ BEGIN
  IF EXISTS (SELECT 1 FROM information_schema.columns
             WHERE table_name = 'distri_cuenta_movimiento' AND column_name = 'detalle') THEN
    UPDATE distri_cuenta_movimiento m SET detalle = (
      SELECT string_agg(CASE WHEN (t.ln ~* '^\s*([-*•]\s*)?\d+([.,]\d+)?\s*x\s' OR t.ln ~* '^\s*total\M'
                                   OR btrim(t.ln) = '')
                              AND t.ln !~* '(siguiente pedido|\msoy\M|\mhacia\M)'
                              AND NOT EXISTS (SELECT 1 FROM orig_texts o WHERE position(o.val IN lower(t.ln)) > 0)
                             THEN t.ln ELSE '(texto borrado en práctica)' END, E'\n' ORDER BY t.ord)
      FROM regexp_split_to_table(m.detalle, E'\n') WITH ORDINALITY AS t(ln, ord))
      WHERE m.detalle IS NOT NULL;
  END IF;
END $$;
UPDATE distri_online_payment p SET move_name = 'Pago ' || p.id WHERE p.move_name IS NOT NULL
  AND EXISTS (SELECT 1 FROM orig_names o WHERE position(o.orig IN lower(p.move_name)) > 0);
UPDATE mail_activity SET note = NULL, summary = NULL, res_name = NULL;
UPDATE ir_attachment SET index_content = NULL WHERE index_content IS NOT NULL;

-- staff contacts (names kept): no personal contact data
UPDATE res_partner SET email = NULL, email_normalized = NULL, phone = NULL, phone_sanitized = NULL,
  distri_whatsapp = NULL, vat = NULL, street = NULL, street2 = NULL, comment = NULL,
  partner_latitude = NULL, partner_longitude = NULL
WHERE id IN (SELECT partner_id FROM res_users WHERE share IS NOT TRUE AND partner_id IS NOT NULL)
  AND id NOT IN (SELECT partner_id FROM res_company WHERE partner_id IS NOT NULL);

-- customers' bank accounts (the company's own accounts are kept)
UPDATE res_partner_bank b SET
  acc_number = '00000031' || lpad(b.id::text, 14, '0'),
  sanitized_acc_number = '00000031' || lpad(b.id::text, 14, '0'),
  acc_holder_name = NULL, note = NULL
WHERE b.partner_id NOT IN (SELECT partner_id FROM res_company WHERE partner_id IS NOT NULL);

-- names copied onto documents
UPDATE account_move m SET invoice_partner_display_name = p.name
FROM res_partner p WHERE p.id = m.partner_id AND m.invoice_partner_display_name IS DISTINCT FROM p.name;
UPDATE account_move SET narration = NULL, invoice_source_email = NULL, access_token = NULL,
  sending_data = NULL
WHERE narration IS NOT NULL OR invoice_source_email IS NOT NULL OR access_token IS NOT NULL
   OR sending_data IS NOT NULL;
UPDATE sale_order SET
  distri_original = NULL, distri_nombre = NULL, distri_telefono = NULL, distri_domicilio = NULL,
  distri_encomienda_nombre = NULL, distri_encomienda_dni = NULL, distri_wa_phone = NULL,
  distri_wa_code = NULL, distri_agil_texto = NULL, distri_comentario = NULL,
  distri_nota_deposito = NULL, note = NULL, client_order_ref = NULL, distri_customer_notice = NULL,
  distri_mp_init_point = NULL, distri_mp_preference_id = NULL, distri_mp_reference = NULL,
  signed_by = NULL, access_token = NULL,
  distri_link_token = CASE WHEN distri_link_token IS NULL THEN NULL
                           ELSE md5(id::text || clock_timestamp()::text || random()::text) END;
UPDATE stock_picking SET note = NULL WHERE note IS NOT NULL;
UPDATE purchase_order SET access_token = NULL WHERE access_token IS NOT NULL;
UPDATE ir_attachment SET access_token = NULL WHERE access_token IS NOT NULL;

-- ------------------------------------------------------------- module data with personal text
DELETE FROM distri_whatsapp_message;
DELETE FROM distri_whatsapp_chat_import;
DELETE FROM distri_arca_name;
DELETE FROM distri_route_gps;
-- customers' locations (distri_ubicacion, 19.0.1.129.105): kept, because
-- practice plans routes with them («Ruta sugerida», pre-assignment), but never
-- a real place (C6, 14/12/2026). The points are shuffled among the customers
-- and each one moved 300-700 m in a random direction: still inside the same
-- towns, never a customer's real door, never another customer's either.
-- Who/when set it is cleared. Rows done are marked in `fuente` («practica:»)
-- and skipped on a later run: the script stays idempotent and the points do
-- not drift a little more on every run. verificar.sh checks it.
DROP TABLE IF EXISTS pg_temp.ubic_src;
DROP TABLE IF EXISTS pg_temp.ubic_dst;
CREATE TEMP TABLE ubic_src AS
SELECT row_number() OVER (ORDER BY random()) AS n, latitude AS lat, longitude AS lng
FROM distri_ubicacion
WHERE coalesce(fuente, '') NOT LIKE 'practica:%'
  AND latitude IS NOT NULL AND longitude IS NOT NULL AND NOT (latitude = 0 AND longitude = 0);
CREATE TEMP TABLE ubic_dst AS
SELECT row_number() OVER (ORDER BY random()) AS n, id,
       300 + random() * 400 AS dist_m, random() * 2 * pi() AS bearing
FROM distri_ubicacion
WHERE coalesce(fuente, '') NOT LIKE 'practica:%'
  AND latitude IS NOT NULL AND longitude IS NOT NULL AND NOT (latitude = 0 AND longitude = 0);
UPDATE distri_ubicacion u SET
  latitude = round((s.lat + d.dist_m * cos(d.bearing) / 111320.0)::numeric, 7),
  longitude = round((s.lng + d.dist_m * sin(d.bearing)
                     / (111320.0 * cos(radians(s.lat::float8))))::numeric, 7)
FROM ubic_dst d JOIN ubic_src s ON s.n = d.n
WHERE u.id = d.id;
UPDATE distri_ubicacion SET user_id = NULL, fecha = NULL,
  fuente = 'practica:' || coalesce(fuente, '')
WHERE coalesce(fuente, '') NOT LIKE 'practica:%';
-- the chatter history of those points (tracked fields keep the old numbers)
UPDATE mail_tracking_value v SET old_value_float = NULL, new_value_float = NULL
FROM ir_model_fields f
WHERE f.id = v.field_id AND f.model = 'distri.ubicacion'
  AND (v.old_value_float IS NOT NULL OR v.new_value_float IS NOT NULL);
DELETE FROM distri_sync_event;
DELETE FROM distri_sync_rejection;
DELETE FROM distri_asignar_cliente;
DELETE FROM distri_importar_pedido;
DELETE FROM distri_rate_hit;
DELETE FROM distri_backup_status;
UPDATE distri_mp_collection SET payer_name = 'Pagador ' || id, payer_cuit = NULL,
  proposal_note = NULL, ignore_note = NULL, conflict_note = NULL, evidence_note = NULL,
  candidate_note = NULL, customer_sources = NULL, sale_detail = NULL, external_reference = NULL,
  online_label = NULL, authorized_conflict = NULL, wholesale_label = NULL;
UPDATE distri_mp_wholesale_rule SET label = 'Mayorista ' || id, note = NULL, conflict_note = NULL,
  cuit = pg_temp.cuit('27' || lpad((80000000 + id)::text, 8, '0'));
UPDATE distri_mp_outgoing SET payer_name = 'Destinatario ' || id, payer_cuit = NULL;
UPDATE distri_payer_identity SET value = 'practica-' || id, holder = NULL;
UPDATE distri_mp_day SET note = NULL, incomplete_reason = NULL;
UPDATE distri_cash_sheet SET note = NULL;
UPDATE distri_cash_sheet_line l SET client_raw = coalesce(p.name, 'Cliente de planilla'), notes = NULL
FROM distri_cash_sheet_line l2 LEFT JOIN res_partner p ON p.id = l2.partner_id
WHERE l2.id = l.id;
UPDATE distri_online_payment SET memo = NULL;
UPDATE distri_balance_review r SET partner_name = coalesce(p.name, 'Cliente'), summary = NULL,
  audited_note = NULL
FROM distri_balance_review r2 LEFT JOIN res_partner p ON p.id = r2.partner_id WHERE r2.id = r.id;
UPDATE distri_balance_review_line SET note = NULL;
-- 26/11/2026: free text with customer names flagged by verificar.sh
UPDATE account_bank_statement_line SET payment_ref = 'Movimiento ' || id WHERE payment_ref IS NOT NULL;
UPDATE distri_caja_movimiento SET note = 'Nota (texto borrado en práctica)' WHERE note IS NOT NULL;
UPDATE distri_caja_movimiento SET who = 'Persona ' || id WHERE who IS NOT NULL;
UPDATE distri_mp_anomaly SET name = 'Anomalía ' || id WHERE name IS NOT NULL;
UPDATE distri_supplier_payment SET note = 'Nota (texto borrado en práctica)' WHERE note IS NOT NULL;
UPDATE distri_balance_adjustment SET motive = 'Ajuste de saldo (texto borrado en práctica)';
UPDATE distri_account_comment SET body = 'Comentario (texto borrado en práctica)';
UPDATE distri_carrier SET phone = '299 555-0999', note = NULL;
UPDATE distri_whatsapp_numero SET name = 'Número de práctica ' || id, phone_number_id = 'practica-' || id;
UPDATE distri_route_case SET candidates = NULL, driver_explanation = NULL, investigation = NULL,
  resolution = NULL;
UPDATE distri_route SET driver_explanation = NULL, departure_note = NULL;
UPDATE distri_route_stop SET comment = NULL;
UPDATE distri_route_expense SET comment = NULL;
UPDATE distri_promised_transfer SET comment = NULL, partial_note = NULL;
UPDATE distri_cash_collection SET note = NULL, memo = NULL;
-- 13/12/2026: free text with customer data flagged by verificar.sh (weekly renewal failed)
UPDATE distri_caja SET reason = 'Motivo (texto borrado en práctica)' WHERE reason IS NOT NULL;
UPDATE distri_caja_cierre SET reopen_reason = 'Motivo (texto borrado en práctica)' WHERE reopen_reason IS NOT NULL;
UPDATE distri_parcel SET ocr_text = NULL WHERE ocr_text IS NOT NULL;
UPDATE distri_route_stop SET not_delivered_reason = 'Motivo (texto borrado en práctica)'
  WHERE not_delivered_reason IS NOT NULL;
UPDATE mail_activity SET feedback = NULL WHERE feedback IS NOT NULL;
-- 26/12/2026: free text of the newer versions. verificar.sh flagged credit_mark,
-- the guides' OCR and the parcel recipient; the others hold the same kind of
-- typed or generated text (payers, reasons, file names) and are blanked before
-- a customer shows up in them. Columns a version does not have are skipped.
DO $$
DECLARE r record;
BEGIN
  FOR r IN
    SELECT c.table_name, c.column_name
    FROM (VALUES
      ('distri_mp_collection', 'credit_mark'), ('distri_parcel_guide', 'ocr_text'),
      ('distri_parcel', 'recipient'), ('distri_parcel', 'comment'),
      ('distri_cobro', 'memo'), ('distri_cobro', 'note'),
      ('distri_cuenta_movimiento', 'distri_owed_note'), ('distri_owed_allocation', 'reason'),
      ('distri_mp_anomaly', 'detail'), ('distri_mp_anomaly', 'review_note'),
      ('distri_mp_audit', 'summary'), ('distri_credit_summary', 'text'),
      ('distri_promised_transfer_history', 'cause'), ('distri_route_credit', 'note'),
      ('distri_caja', 'opening_note'), ('distri_caja_cierre', 'reason'),
      ('distri_supplier_payment', 'receipt_filename'),
      ('distri_receipt_upload_attempt', 'file_name')
    ) AS t(table_name, column_name)
    JOIN information_schema.columns c USING (table_name, column_name)
    JOIN information_schema.tables b ON b.table_schema = c.table_schema AND b.table_name = c.table_name
    WHERE c.table_schema = 'public' AND b.table_type = 'BASE TABLE'
      AND c.data_type IN ('character varying', 'text')
  LOOP
    EXECUTE format('UPDATE %I SET %I = %L WHERE %I IS NOT NULL AND %I <> %L',
                   r.table_name, r.column_name, 'Texto borrado en práctica',
                   r.column_name, r.column_name, 'Texto borrado en práctica');
  END LOOP;
END $$;
-- draft-sale screen state (JSON with the typed customer data) and the typed shop/contact names
UPDATE sale_order SET distri_borrador_datos = NULL, distri_comercio = NULL, distri_contacto_nombre = NULL
  WHERE distri_borrador_datos IS NOT NULL OR distri_comercio IS NOT NULL OR distri_contacto_nombre IS NOT NULL;

-- ------------------------------------------------------------- chatter and mail
UPDATE mail_message SET
  body = CASE WHEN body IS NULL OR body = '' THEN body ELSE '<p>(Texto borrado en el entorno de práctica)</p>' END,
  subject = NULL, email_from = NULL, reply_to = NULL, incoming_email_cc = NULL,
  outgoing_email_to = NULL, incoming_email_to = NULL;
UPDATE mail_tracking_value SET old_value_char = NULL, new_value_char = NULL,
  old_value_text = NULL, new_value_text = NULL;
DELETE FROM mail_mail;
DELETE FROM ir_mail_server;
DELETE FROM fetchmail_server;
UPDATE mail_alias_domain SET name = 'practica.invalid', default_from = NULL;
DELETE FROM website_visitor;
DELETE FROM sms_sms;

-- ------------------------------------------------------------- files
-- only the files the practice needs: product images, website, assets...
-- (receipts, WhatsApp media, invoice PDFs, customer images are dropped; the
-- golden filestore then copies only the files still referenced)
DELETE FROM ir_attachment
WHERE res_model IS NOT NULL
  AND res_model NOT IN ('product.template', 'product.product', 'product.category',
                        'product.public.category', 'ir.ui.view', 'ir.ui.menu', 'payment.method',
                        'payment.provider', 'spreadsheet.dashboard', 'website', 'website.page',
                        'res.lang', 'res.company', 'res.country', 'onboarding.onboarding.step',
                        'ir.module.module', 'theme.ir.attachment');

-- ------------------------------------------------------------- users
-- real staff: archived, no password, no 2FA/OAuth. Odoo needs one active
-- administrator: base.user_admin stays active but WITHOUT password (no one
-- can log in as it; maintenance is done with `odoo shell`).
UPDATE res_users SET active = (id IN (SELECT res_id FROM ir_model_data WHERE module = 'base' AND name = 'user_admin')),
  password = NULL, totp_secret = NULL, oauth_access_token = NULL,
  oauth_uid = NULL, oauth_provider_id = NULL, signature = NULL
WHERE id <> 1 AND login NOT LIKE 'practica.%';
-- customers' portal logins were their e-mails (the practice portal user
-- «practica.cliente» of distri_practica keeps its login)
UPDATE res_users SET login = 'cliente.' || id || '@practica.invalid'
WHERE share AND login NOT IN ('public', 'portaltemplate') AND login NOT LIKE 'cliente.%@practica.invalid'
  AND login NOT LIKE 'practica.%';
DELETE FROM res_users_apikeys;
DELETE FROM auth_passkey_key;
DELETE FROM auth_totp_device;
DELETE FROM res_users_log;
DELETE FROM res_device_log;
DELETE FROM res_device;
DELETE FROM mail_push_device;
DELETE FROM mail_push;
DELETE FROM mail_presence;
DELETE FROM bus_bus;
DELETE FROM ir_logging;
DELETE FROM res_config_settings;
UPDATE auth_oauth_provider SET client_id = NULL, enabled = false;
DELETE FROM iap_account;
UPDATE website SET domain = :'base_url', google_analytics_key = NULL, google_maps_api_key = NULL,
  plausible_shared_key = NULL, google_search_console = NULL;

-- ------------------------------------------------------------- crons: none
-- One exception (owner, 14/12/2026): «Planificación: preasignación
-- automática» (distri_pedido 19.0.1.129.116+, data/preasignacion_cron.xml),
-- the only way the pre-assignment runs from that version on. It only reads
-- and writes routes of this database and does nothing while the parameter
-- distri_pedido.preasignacion is off or paused. verificar.sh allows only it.
-- Nothing when the version does not ship it yet.
UPDATE ir_cron SET active = false WHERE active;
UPDATE ir_cron SET active = true
WHERE id IN (SELECT res_id FROM ir_model_data
             WHERE module = 'distri_pedido' AND name = 'cron_preasignacion' AND model = 'ir.cron');

-- ------------------------------------------------------------- system parameters
-- blank every token / secret (also the ones a future version may add)
UPDATE ir_config_parameter SET value = ''
WHERE key ~* '(token|secret|password|passwd|api_?key|client_id|client_identifier|webhook)'
  AND key NOT IN ('database.secret');
INSERT INTO ir_config_parameter (key, value, create_uid, write_uid, create_date, write_date)
SELECT k, '', 1, 1, now() AT TIME ZONE 'utc', now() AT TIME ZONE 'utc'
FROM unnest(ARRAY['distri_pedido.wa_access_token', 'distri_pedido.wa_app_secret',
                  'distri_pedido.wa_verify_token', 'distri_pedido.wa_phone_number_id',
                  'distri_pedido.wa_waba_id', 'distri_pedido.mp_access_token',
                  'distri_pedido.mp_client_secret', 'distri_pedido.mp_webhook_secret',
                  'distri_pedido.mp_oauth_read_token', 'distri_pedido.mp_oauth_read_user_id',
                  'distri_pedido.mp_oauth_pending', 'iap_vies.client_token',
                  'iap_vies.client_identifier', 'auth_oauth.google_client_id']) AS k
ON CONFLICT (key) DO UPDATE SET value = '', write_date = now() AT TIME ZONE 'utc';

INSERT INTO ir_config_parameter (key, value, create_uid, write_uid, create_date, write_date)
SELECT k, v, 1, 1, now() AT TIME ZONE 'utc', now() AT TIME ZONE 'utc'
FROM (VALUES
  ('auth_oauth.google_enabled', 'False'),
  ('distri_pedido.mp_enabled', '0'),
  ('distri_pedido.mp_link_habilitado', '0'),
  ('distri_pedido.mp_carpeta_reportes', '/nonexistent/practica'),
  ('distri_pedido.agil_url', 'http://127.0.0.1:9/'),
  ('distri_pedido.catalogo_agil', '1'),  -- same catalog as production (AgilPedido copy); the sync cron stays off
  ('distri_pedido.agilpedido_wa_auto', '0'),
  ('distri_pedido.revendedor_codigo', md5(random()::text || clock_timestamp()::text)),
  ('distri_pedido.alias_titular', 'Distri Neuquén (práctica)'),
  ('distri_pedido.alias_transferencia', 'PRACTICA.DISTRI.NQN'),
  -- the practice line (owner, 19/11/2026): only in wa.me links and texts; the
  -- WhatsApp Cloud API stays off (no tokens). Production uses another number.
  ('distri_pedido.telefono_empresa', '2994646085'),
  ('distri_pedido.whatsapp_empresa', '5492994646085'),
  ('web.base.url', :'base_url'),
  ('web.base.url.freeze', 'True'),
  -- wkhtmltopdf reads report assets from the container itself
  ('report.url', 'http://127.0.0.1:8069'),
  ('database.uuid', gen_random_uuid()::text),
  ('database.secret', gen_random_uuid()::text || gen_random_uuid()::text),
  ('database.is_neutralized', 'True'),
  ('distri_practica.activo', '1'),
  -- mirror mode (owner, 25/11/2026): no orange banner on the staff screens,
  -- they look like production; the landing keeps it (distri_practica ir_http)
  ('distri_practica.espejo', '1')
) AS t(k, v)
ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, write_date = now() AT TIME ZONE 'utc';
-- distri_practica 19.0.1.4.0: no access code any more (only the production
-- pass gets in); drop the parameter older goldens still carry
DELETE FROM ir_config_parameter WHERE key = 'distri_practica.codigo';

COMMIT;

-- report (no secret values printed)
SELECT 'clientes anonimizados' AS que, count(*)::text AS valor FROM anon
UNION ALL SELECT 'usuarios activos', string_agg(login, ', ' ORDER BY login) FROM res_users WHERE active
UNION ALL SELECT 'crons activos', count(*)::text FROM ir_cron WHERE active
UNION ALL SELECT 'ubicaciones (puntos movidos)', count(*)::text FROM distri_ubicacion
  WHERE fuente LIKE 'practica:%' AND latitude IS NOT NULL AND NOT (latitude = 0 AND longitude = 0)
UNION ALL SELECT 'servidores de correo', count(*)::text FROM ir_mail_server
UNION ALL SELECT 'adjuntos', count(*)::text FROM ir_attachment;
