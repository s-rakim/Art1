-- Shop lists only show products that have at least one photo, so adding or
-- removing a product's photos can move it in or out of search. Tell the search
-- service when that happens, the same way variant and product edits do.
create or replace function product_images_changed() returns trigger
language plpgsql as $$
begin
    perform pg_notify('catalog_changed', 'product:' || coalesce(new.product_id, old.product_id));
    return null;
end $$;

drop trigger if exists product_images_notify on product_images;
create trigger product_images_notify
    after insert or delete on product_images
    for each row execute function product_images_changed();
