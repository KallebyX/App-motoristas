-- ORY-69: preserve company-scoped read while requiring an authorized role for mutation.
-- Existing RLS stays enabled. No table grants or changes to user memberships.
-- Supabase deployment requires independent review; do not apply to a live database from this PR.
drop policy drivers_company_rw on public.drivers;

create policy drivers_company_read on public.drivers
  for select to authenticated
  using (company_id = public.current_company_id());

create policy drivers_company_insert on public.drivers
  for insert to authenticated
  with check (
    company_id = public.current_company_id()
    and exists (
      select 1 from public.company_members m
      where m.user_id = (select auth.uid())
        and m.company_id = drivers.company_id
        and m.role in ('owner', 'manager')
    )
  );

create policy drivers_company_update on public.drivers
  for update to authenticated
  using (
    company_id = public.current_company_id()
    and exists (
      select 1 from public.company_members m
      where m.user_id = (select auth.uid())
        and m.company_id = drivers.company_id
        and m.role in ('owner', 'manager')
    )
  )
  with check (
    company_id = public.current_company_id()
    and exists (
      select 1 from public.company_members m
      where m.user_id = (select auth.uid())
        and m.company_id = drivers.company_id
        and m.role in ('owner', 'manager')
    )
  );

create policy drivers_company_delete on public.drivers
  for delete to authenticated
  using (
    company_id = public.current_company_id()
    and exists (
      select 1 from public.company_members m
      where m.user_id = (select auth.uid())
        and m.company_id = drivers.company_id
        and m.role in ('owner', 'manager')
    )
  );
