// Gives a node-postgres connection pool the same small shape as PGlite, so the ledger code runs on a real server unchanged.
import type { Pool } from 'pg';
import type { Db } from './ledger.ts';

export function pgDb(pool: Pool): Db {
  return {
    query: (sql, params) => pool.query(sql, params as any[]),
    exec: (sql) => pool.query(sql),
    // One connection for the whole transaction, as BEGIN and COMMIT must travel on the same one.
    async transaction(fn) {
      const c = await pool.connect();
      try {
        await c.query('begin');
        const result = await fn({ query: (sql, params) => c.query(sql, params as any[]), exec: (sql) => c.query(sql) });
        await c.query('commit'); // the deferred balance checks run here and can still refuse
        return result;
      } catch (e) {
        await c.query('rollback').catch(() => {});
        throw e;
      } finally {
        c.release();
      }
    },
  };
}
