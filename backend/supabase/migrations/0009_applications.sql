-- Applications: interviews and agreed commission.
--
-- Vendors and riders apply on the website. The admins go through each
-- application, book an interview, and agree a commission rate with the
-- applicant before approving them. Both are stored on the application row
-- (the store for vendors, the rider row for riders) so the applicant can see
-- when and where the interview is, and the agreed rate is what the money
-- code uses from then on.
--
-- Applicants also give a phone number and an ID number with the form. A
-- vendor's are kept in stores.application (contact), which only the admins
-- and the owner can read; a rider's ID goes in riders.id_number.
--
-- commission_rate is null until an admin agrees one. Null means the default
-- still applies: the store plan's rate for vendors, and the rider rate in
-- Admin > Pricing for riders.

alter table stores
    add column if not exists interview_at    timestamptz,
    add column if not exists interview_place text check (char_length(interview_place) <= 200),
    add column if not exists commission_rate numeric(5, 4)
        check (commission_rate >= 0 and commission_rate < 1);

alter table riders
    -- National ID or passport number, asked for on the hiring form. Only the
    -- admins see it. Older applications don't have one.
    add column if not exists id_number       text check (char_length(id_number) <= 30),
    add column if not exists interview_at    timestamptz,
    add column if not exists interview_place text check (char_length(interview_place) <= 200),
    add column if not exists commission_rate numeric(5, 4)
        check (commission_rate >= 0 and commission_rate <= 1);

-- Checkout charges a store its agreed commission when it has one, and the
-- plan's rate otherwise. The rest of place_order is unchanged from 0002.
create or replace function place_order(
    p_user            uuid,
    p_address         jsonb,
    p_coupon          text    default null,
    p_shipping_flat   integer default 0,
    p_free_ship_over  integer default 0,
    p_tax_rate        numeric default 0,
    p_payment_method  text    default 'cod'
) returns uuid
language plpgsql as $$
declare
    v_cart       uuid;
    v_order      uuid;
    v_currency   char(3);
    v_bad        record;
    v_coupon     coupons%rowtype;
    v_subtotal   integer;
    v_discount   integer := 0;
    v_shipping   integer;
    v_tax        integer;
    v_base       integer;
begin
    select id into v_cart from carts where user_id = p_user;
    if v_cart is null or not exists (select 1 from cart_items where cart_id = v_cart) then
        raise exception 'cart_empty' using errcode = 'MK409', detail = 'Your cart is empty.';
    end if;

    -- Lock every variant in the cart in a stable order so two checkouts that
    -- share items cannot deadlock or oversell.
    perform 1 from product_variants
      where id in (select variant_id from cart_items where cart_id = v_cart)
      order by id
      for update;

    select ci.quantity, v.stock, v.min_order_qty, v.is_active, v.sku,
           p.title, p.status as product_status, s.status as store_status
      into v_bad
      from cart_items ci
      join product_variants v on v.id = ci.variant_id
      join products p on p.id = v.product_id
      join stores s on s.id = p.store_id
     where ci.cart_id = v_cart
       and (not v.is_active or p.status <> 'active' or s.status <> 'active'
            or ci.quantity > v.stock or ci.quantity < v.min_order_qty)
     limit 1;

    if found then
        if not v_bad.is_active or v_bad.product_status <> 'active' or v_bad.store_status <> 'active' then
            raise exception 'item_unavailable' using errcode = 'MK409',
                detail = format('%s is no longer available.', v_bad.title);
        elsif v_bad.quantity > v_bad.stock then
            raise exception 'out_of_stock' using errcode = 'MK409',
                detail = format('Only %s left of %s.', v_bad.stock, v_bad.title);
        else
            raise exception 'below_minimum' using errcode = 'MK422',
                detail = format('%s has a minimum order of %s.', v_bad.title, v_bad.min_order_qty);
        end if;
    end if;

    select min(p.currency) into v_currency
      from cart_items ci
      join product_variants v on v.id = ci.variant_id
      join products p on p.id = v.product_id
     where ci.cart_id = v_cart
    having count(distinct p.currency) = 1;
    if v_currency is null then
        raise exception 'mixed_currency' using errcode = 'MK422',
            detail = 'All items in one checkout must share a currency.';
    end if;

    if p_coupon is not null and length(trim(p_coupon)) > 0 then
        select * into v_coupon from coupons where code = upper(trim(p_coupon)) for update;
        if not found or not v_coupon.is_active
           or (v_coupon.starts_at is not null and v_coupon.starts_at > now())
           or (v_coupon.ends_at is not null and v_coupon.ends_at < now())
           or (v_coupon.max_redemptions is not null and v_coupon.redemptions >= v_coupon.max_redemptions) then
            raise exception 'coupon_invalid' using errcode = 'MK422',
                detail = 'That coupon code is not valid right now.';
        end if;
    end if;

    if p_payment_method not in ('cod', 'bank_transfer', 'card') then
        raise exception 'bad_payment_method' using errcode = 'MK422', detail = 'Unknown payment method.';
    end if;

    insert into orders (number, user_id, currency, subtotal_cents, total_cents, shipping_address, coupon_code,
                        payment_method)
    values ('BZ-' || to_char(now(), 'YYMMDD') || '-' || nextval('order_number_seq'),
            p_user, v_currency, 0, 0, p_address, v_coupon.code, p_payment_method)
    returning id into v_order;

    -- One store order per seller. Cash on delivery orders go straight to
    -- the store to pack; the others wait for payment.
    insert into store_orders (order_id, store_id, subtotal_cents, shipping_cents, status)
    select v_order, p.store_id,
           sum(variant_unit_price(v.price_cents, v.tier_prices, ci.quantity) * ci.quantity),
           0,
           case when p_payment_method = 'cod' then 'processing' else 'pending' end
      from cart_items ci
      join product_variants v on v.id = ci.variant_id
      join products p on p.id = v.product_id
     where ci.cart_id = v_cart
     group by p.store_id;

    update store_orders
       set shipping_cents = case when p_free_ship_over > 0 and subtotal_cents >= p_free_ship_over
                                 then 0 else p_shipping_flat end
     where order_id = v_order;

    insert into order_items (order_id, store_order_id, product_id, variant_id, title, variant_title,
                             sku, image_url, unit_price_cents, quantity, line_total_cents)
    select v_order, so.id, p.id, v.id, p.title, v.title, v.sku,
           (select url from product_images i where i.product_id = p.id order by sort limit 1),
           variant_unit_price(v.price_cents, v.tier_prices, ci.quantity),
           ci.quantity,
           variant_unit_price(v.price_cents, v.tier_prices, ci.quantity) * ci.quantity
      from cart_items ci
      join product_variants v on v.id = ci.variant_id
      join products p on p.id = v.product_id
      join store_orders so on so.order_id = v_order and so.store_id = p.store_id
     where ci.cart_id = v_cart;

    select sum(subtotal_cents) into v_subtotal from store_orders where order_id = v_order;

    -- Coupons. A store coupon is funded by that store and comes off its
    -- payout. A marketplace coupon is funded by the platform.
    if v_coupon.code is not null then
        if v_coupon.store_id is not null then
            select subtotal_cents into v_base from store_orders
             where order_id = v_order and store_id = v_coupon.store_id;
            v_base := coalesce(v_base, 0);
        else
            v_base := v_subtotal;
        end if;

        if v_base = 0 or v_base < v_coupon.min_subtotal_cents then
            raise exception 'coupon_not_applicable' using errcode = 'MK422',
                detail = 'Your cart does not qualify for that coupon.';
        end if;

        v_discount := least(v_base,
            case v_coupon.kind when 'percent' then round(v_base * least(v_coupon.value, 100) / 100.0)::integer
                               else v_coupon.value end);

        if v_coupon.store_id is not null then
            update store_orders set discount_cents = v_discount
             where order_id = v_order and store_id = v_coupon.store_id;
        end if;

        update coupons set redemptions = redemptions + 1 where code = v_coupon.code;
    end if;

    -- What the marketplace keeps from each store order.
    update store_orders so
       set commission_cents = round((so.subtotal_cents - so.discount_cents) * coalesce(s.commission_rate, pl.commission_rate))::integer,
           fee_cents        = pl.per_item_fee_cents * q.units
      from stores s
      join store_plans pl on pl.id = s.plan_id,
           (select store_order_id, sum(quantity)::integer units
              from order_items where order_id = v_order group by store_order_id) q
     where so.order_id = v_order and s.id = so.store_id and q.store_order_id = so.id;

    update store_orders
       set payout_cents = subtotal_cents - discount_cents + shipping_cents - commission_cents - fee_cents
     where order_id = v_order;

    select sum(shipping_cents) into v_shipping from store_orders where order_id = v_order;
    v_tax := round((v_subtotal - v_discount) * coalesce(p_tax_rate, 0))::integer;

    update orders
       set subtotal_cents = v_subtotal,
           discount_cents = v_discount,
           shipping_cents = v_shipping,
           tax_cents      = v_tax,
           total_cents    = v_subtotal - v_discount + v_shipping + v_tax
     where id = v_order;

    -- Reserve the stock now; an unpaid order gives it back when it expires.
    update product_variants v
       set stock = v.stock - ci.quantity
      from cart_items ci
     where ci.cart_id = v_cart and ci.variant_id = v.id;

    delete from cart_items where cart_id = v_cart;
    return v_order;
end $$;
