---
package: data
load-when:
  - prompt: '(?i)duckdb'
  - command: '\bduckdb\b'
---
# DuckDB

## A `CREATE VIEW` can't take a bound parameter

DuckDB refuses a prepared parameter (`?` or `$1`) anywhere in a `CREATE VIEW` statement, because the view
stores its query text and has no value to bind later. `con.execute("CREATE VIEW v AS SELECT * FROM
read_parquet(?)", [files])` fails. Write the value into the SQL as a literal instead, quoting each string
(`'` doubled inside it), or bind the parameter in the query that reads the data rather than in the view.
