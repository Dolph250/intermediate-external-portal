// sql.js (SQLite compiled to WebAssembly) ships without type definitions; only what convert.ts uses.
declare module 'sql.js' {
  interface Statement { run(params?: any[]): void; free(): void }
  interface Database { run(sql: string, params?: any[]): void; prepare(sql: string): Statement; export(): Uint8Array; close(): void }
  interface SqlJsStatic { Database: new () => Database }
  const initSqlJs: (config?: { locateFile?: (file: string) => string }) => Promise<SqlJsStatic>
  export default initSqlJs
}
