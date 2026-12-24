import os, subprocess, tempfile, shutil
# Only launch an isolated local cluster. Do not accept a connection string or inherit PG settings.
for key in list(os.environ):
    if key.startswith('PG'):
        os.environ.pop(key, None)
import psycopg2
from pathlib import Path
base = [shutil.which('pg_ctl') or '/opt/homebrew/bin/pg_ctl']
initdb = shutil.which('initdb') or '/opt/homebrew/bin/initdb'
def run(args):
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=35)
migration = (Path(__file__).resolve().parents[1] / 'supabase' / 'migrations' / '20261224034332_driver_role_scoped_writes.sql').read_text()
with tempfile.TemporaryDirectory(prefix='ory69-qa-pg-') as td:
    root=Path(td).resolve(); data=root/'data'; port=54594
    started=False
    conn=None
    try:
        run([initdb,'-D',str(data),'--username=qa','--locale=C','--encoding=UTF8','--auth-host=reject','--auth-local=trust'])
        run(base+['-D',str(data),'-w','-t','30','-l',str(root/'pg.log'),'-o',f"-c listen_addresses='' -k {root} -p {port}",'start'])
        started=True
        conn=psycopg2.connect(dbname='postgres',user='qa',host=str(root),port=port,connect_timeout=5,options='-c statement_timeout=10000')
        conn.autocommit=True
        cur=conn.cursor()
        cur.execute("select current_setting('data_directory'), current_setting('listen_addresses'), inet_server_addr() is null")
        location,listen,unix=cur.fetchone()
        assert Path(location).resolve()==data and listen=='' and unix
        print('DISPOSABLE_SOCKET_ONLY=PASS')
        # Exact RLS predicate and helper from repository, minimal fixture tables only.
        cur.execute("""
          create role authenticated nologin;
          create schema auth;
          create function auth.uid() returns uuid language sql stable as $$
            select nullif(current_setting('request.jwt.claim.sub', true), '')::uuid
          $$;
          grant usage on schema auth to authenticated;
          create table company_members(user_id uuid primary key, company_id uuid not null, role text not null check(role in ('owner','manager','viewer')));
          create table drivers(id uuid primary key, company_id uuid not null, marker text not null);
          alter table company_members enable row level security;
          alter table drivers enable row level security;
          create or replace function current_company_id() returns uuid
          language sql stable security definer set search_path = public, pg_temp
          as $$ select company_id from company_members where user_id = auth.uid() limit 1; $$;
          create policy members_self_select on company_members for select using (company_id = current_company_id());
          create policy drivers_company_rw on drivers
            for all using (company_id = current_company_id())
            with check (company_id = current_company_id());
        """)
        # All identifiers are fabricated UUIDs; these are not people or worker rows.
        A='00000000-0000-0000-0000-000000000001'
        B='00000000-0000-0000-0000-000000000002'
        owner='00000000-0000-0000-0000-000000000011'
        manager='00000000-0000-0000-0000-000000000012'
        viewer='00000000-0000-0000-0000-000000000013'
        other='00000000-0000-0000-0000-000000000014'
        row='00000000-0000-0000-0000-000000000021'
        otherrow='00000000-0000-0000-0000-000000000022'
        cur.executemany('insert into company_members values (%s,%s,%s)',[(owner,A,'owner'),(manager,A,'manager'),(viewer,A,'viewer'),(other,B,'owner')])
        cur.executemany('insert into drivers values (%s,%s,%s)',[(row,A,'fixture'),(otherrow,B,'fixture')])
        def check(uid, sql, params=()):
            cur.execute('begin')
            try:
                cur.execute('set local role authenticated')
                cur.execute("select set_config('request.jwt.claim.sub',%s,true)",(uid or '',))
                cur.execute(sql,params)
                return ('rows',cur.rowcount)
            except psycopg2.Error as exc:
                return ('sqlstate',exc.pgcode)
            finally:
                cur.execute('rollback')
        update="update drivers set marker='changed' where id=%s returning id"
        select="select marker from drivers where id=%s"
        delete="delete from drivers where id=%s returning id"
        insert="insert into drivers values ('00000000-0000-0000-0000-000000000099',%s,'fixture')"
        # Source has no explicit table-level grant; distinguish conditional privilege from RLS.
        cur.execute('grant select on company_members,drivers to authenticated')
        pre=check(viewer,update,(row,))
        assert pre==('sqlstate','42501'); print('NO_UPDATE_GRANT_DENIES=PASS')
        cur.execute('grant insert,update,delete on drivers to authenticated')
        checks=[
          ('owner_same',owner,update,(row,),('rows',1)),
          ('manager_same',manager,update,(row,),('rows',1)),
          ('viewer_same_should_deny',viewer,update,(row,),('rows',0)),
          ('other_company',other,update,(row,),('rows',0)),
          ('no_uid',None,update,(row,),('rows',0)),
          ('viewer_delete_should_deny',viewer,delete,(row,),('rows',0)),
          ('viewer_insert_should_deny',viewer,insert,(A,),('sqlstate','42501')),
          ('move_to_other_company',manager,'update drivers set company_id=%s where id=%s returning id',(B,row),('sqlstate','42501')),
        ]
        orig=[(name,check(uid,sql,params),want) for name,uid,sql,params,want in checks]
        for name,result,want in orig:
            print('ORIGINAL',name,result,'PASS' if result==want else 'FAIL')
        assert [name for name,result,want in orig if result!=want]==['viewer_same_should_deny','viewer_delete_should_deny','viewer_insert_should_deny']
        # Execute only the candidate migration in this disposable minimal schema.
        cur.execute(migration)
        candidate=[(name,check(uid,sql,params),want) for name,uid,sql,params,want in checks]
        candidate.extend([
          ('viewer_same_read',check(viewer,select,(row,)),('rows',1)),
          ('viewer_other_read',check(viewer,select,(otherrow,)),('rows',0)),
          ('manager_insert',check(manager,insert,(A,)),('rows',1)),
          ('manager_delete',check(manager,delete,(row,)),('rows',1)),
        ])
        for name,result,want in candidate:
            print('CANDIDATE',name,result,'PASS' if result==want else 'FAIL')
        assert all(result==want for _,result,want in candidate)
        print('ORIGINAL_EXPECTED_PASS=5/8 CANDIDATE_PASS=12/12')
        cur.close()
    finally:
        if conn is not None: conn.close()
        if started:
            run(base+['-D',str(data),'-w','-t','30','-m','fast','stop'])
            print('DISPOSABLE_CLUSTER_STOPPED=PASS')
print('DISPOSABLE_DIRECTORY_REMOVED=PASS')
