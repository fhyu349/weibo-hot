-- 微博热搜 · Supabase 常开采样（pg_cron + pg_net）
--
-- 目标：不依赖 GitHub Actions 的不可靠 schedule，每 10 分钟抓一次主榜，
--      把**原始 API 响应**写进 weibo_snapshots；本机再接续折成“词条档案”。
--
-- 在 Supabase Dashboard → SQL Editor 整段执行一次即可。执行前确认：
--   1) Database → Extensions 里 pg_cron、pg_net 可用（没有就在界面里启用）；
--   2) weibo_snapshots 表已存在（本项目已有；下面也做了 if not exists）。
--
-- 执行后先手动测一次：
--   select public.weibo_fetch();
--   -- 等 10 秒
--   select id, status_code, left(content, 200) as head
--   from net._http_response order by id desc limit 1;
-- 如果 status_code=200 且 head 是 {"ok":1,...}，说明 Supabase 出网能访问微博；
-- 如果是 HTML/403，改用 GitHub workflow_dispatch 或国内 VPS，别继续用 pg_net。

create extension if not exists pg_cron;
create extension if not exists pg_net;

create table if not exists public.weibo_snapshots (
  t     timestamptz primary key,
  items jsonb not null
);

-- 每次抓取的请求台账：pg_net 是异步的，抓取和入库分两个 cron 跑
create table if not exists public.weibo_fetch_log (
  id           bigint generated always as identity primary key,
  request_id   bigint not null,
  requested_at timestamptz not null default now(),
  processed    boolean not null default false
);
create index if not exists weibo_fetch_log_pending
  on public.weibo_fetch_log (processed, requested_at);

-- 抓取：只发请求，不等响应
create or replace function public.weibo_fetch()
returns bigint
language plpgsql
security definer
as $$
declare
  rid bigint;
begin
  select net.http_get(
    url := 'https://weibo.com/ajax/side/hotSearch',
    headers := jsonb_build_object(
      'User-Agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
      'Referer', 'https://weibo.com/',
      'Accept', 'application/json, text/plain, */*',
      'Accept-Language', 'zh-CN,zh;q=0.9'
    ),
    timeout_milliseconds := 20000
  ) into rid;

  insert into public.weibo_fetch_log(request_id) values (rid);
  return rid;
end $$;

-- 入库：把 1 分钟前发出的、已经回来的响应体整段写进快照
-- items 存完整 API 响应（{"ok":1,"data":{"realtime":[...]}}），本机接续时解析
create or replace function public.weibo_ingest()
returns integer
language plpgsql
security definer
as $$
declare
  n integer := 0;
begin
  with pending as (
    select l.id, l.request_id
    from public.weibo_fetch_log l
    where not l.processed
      and l.requested_at < now() - interval '45 seconds'
    order by l.id
    limit 20
  ), resp as (
    select p.id, r.content
    from pending p
    join net._http_response r on r.id = p.request_id
    where r.status_code = 200
      and r.content is not null
      and length(r.content) > 20
      and left(ltrim(r.content), 1) = '{'
  ), ins as (
    insert into public.weibo_snapshots(t, items)
    select now(), content::jsonb from resp
    returning 1
  )
  update public.weibo_fetch_log l
  set processed = true
  where l.id in (select id from resp);

  get diagnostics n = row_count;

  -- 失败/超时的请求别无限堆积：10 分钟后统一标记已处理
  update public.weibo_fetch_log
  set processed = true
  where not processed and requested_at < now() - interval '10 minutes';

  return n;
end $$;

-- 快照只留 15 天；词条档案在本机长期保存
create or replace function public.weibo_cleanup()
returns void
language sql
security definer
as $$
  delete from public.weibo_snapshots where t < now() - interval '15 days';
  delete from public.weibo_fetch_log where requested_at < now() - interval '3 days';
$$;

-- 重建定时任务（先清同名，避免重复）
do $$
begin
  perform cron.unschedule(jobname)
  from cron.job
  where jobname in ('weibo-fetch', 'weibo-ingest', 'weibo-cleanup');
exception when others then
  null;
end $$;

select cron.schedule('weibo-fetch',   '*/10 * * * *',   $$select public.weibo_fetch();$$);
select cron.schedule('weibo-ingest',  '1-59/10 * * * *', $$select public.weibo_ingest();$$);
select cron.schedule('weibo-cleanup', '15 0 * * *',     $$select public.weibo_cleanup();$$);

-- 安全加固：函数默认对 PUBLIC 可执行，anon 键拿到后能反复触发抓取/清理。
-- cron 以 definer（postgres）运行，不受影响；本机只需要 SELECT 快照。
-- 如果你已经执行过上面的 SQL，只需单独执行这一段即可。
revoke execute on function public.weibo_fetch()   from public, anon, authenticated;
revoke execute on function public.weibo_ingest()  from public, anon, authenticated;
revoke execute on function public.weibo_cleanup() from public, anon, authenticated;
grant execute on function public.weibo_fetch()   to service_role;
grant execute on function public.weibo_ingest()  to service_role;
grant execute on function public.weibo_cleanup() to service_role;

-- 查看任务与最近一次抓取
-- select jobid, jobname, schedule, active from cron.job order by jobid;
-- select id, request_id, requested_at, processed from public.weibo_fetch_log order by id desc limit 5;
-- select t, jsonb_array_length(items->'data'->'realtime') as n from public.weibo_snapshots order by t desc limit 5;
