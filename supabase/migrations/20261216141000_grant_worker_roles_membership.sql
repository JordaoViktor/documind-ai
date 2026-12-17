-- Local postgres connection uses SET ROLE to exercised least-privilege roles.
grant documind_worker to postgres;
grant documind_dispatcher to postgres;
