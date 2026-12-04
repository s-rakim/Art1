-- More of the money trail in the audit log: payouts and settlements, and
-- every change to the site settings. The settings hold the till and bank
-- account every buyer pays into, so a changed account number is the change
-- most worth being able to trace.

create or replace function audit_row() returns trigger language plpgsql as $$
declare
    v_actor  uuid := nullif(current_setting('app.actor', true), '')::uuid;
    v_old    jsonb := case when tg_op <> 'INSERT' then to_jsonb(old) - 'raw_text' end;
    v_new    jsonb := case when tg_op <> 'DELETE' then to_jsonb(new) - 'raw_text' end;
    v_row    jsonb := coalesce(v_new, v_old);
    v_action text := lower(tg_op);
    v_id     uuid;
begin
    if tg_op = 'UPDATE' then
        if v_new - 'updated_at' - 'updated_by' = v_old - 'updated_at' - 'updated_by' then
            return null;
        end if;
        if v_new->>'status' is distinct from v_old->>'status' then
            v_action := v_new->>'status';
        end if;
        -- Keep only what changed, so the settings row doesn't repeat itself.
        if tg_table_name = 'app_settings' then
            select jsonb_object_agg(o.key, o.value) into v_old
              from jsonb_each(v_old) o
             where o.value is distinct from v_new->o.key and o.key not in ('updated_at', 'updated_by');
            select jsonb_object_agg(n.key, n.value) into v_new
              from jsonb_each(v_new) n
             where n.key in (select jsonb_object_keys(v_old));
        end if;
    end if;
    -- app_settings is a single row keyed by true; it gets the nil uuid.
    v_id := case when tg_table_name = 'app_settings' then '00000000-0000-0000-0000-000000000000'::uuid
                 else (v_row->>'id')::uuid end;
    if tg_table_name = 'app_settings' then
        v_actor := coalesce(v_actor, (v_row->>'updated_by')::uuid);
    end if;
    insert into audit_log (entity, entity_id, store_id, action, actor_id, before, after)
    values (tg_table_name, v_id, (v_row->>'store_id')::uuid, v_action, v_actor, v_old, v_new);
    return null;
end $$;

drop trigger if exists payouts_audit on payouts;
create trigger payouts_audit
    after insert or update or delete on payouts
    for each row execute function audit_row();

drop trigger if exists app_settings_audit on app_settings;
create trigger app_settings_audit
    after update on app_settings
    for each row execute function audit_row();
