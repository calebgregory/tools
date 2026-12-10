---
package: data
load-when:
  - prompt: '(?i)\b(duckdb|parquet|pyarrow)\b'
  - command: '\bduckdb\b'
---
# Data processing: DuckDB, pyarrow and parquet

## A `CREATE VIEW` can't take a bound parameter

DuckDB refuses a prepared parameter (`?` or `$1`) anywhere in a `CREATE VIEW` statement, because the view
stores its query text and has no value to bind later. `con.execute("CREATE VIEW v AS SELECT * FROM
read_parquet(?)", [files])` fails. Write the value into the SQL as a literal instead, quoting each string
(`'` doubled inside it), or bind the parameter in the query that reads the data rather than in the view.

## Read one parquet file with `ParquetFile`, not `read_table`

Read one file with `pq.ParquetFile(path).read()` or `.read_row_group(i)`, not `pq.read_table(path)`.
`read_table` infers hive partition columns from `key=value` segments of the path and adds them as
dictionary columns, so a file under `region=south/batch=000/` comes back with two columns it does not
hold. `partitioning=None` is the equivalent on `read_table`.

## Choose input and output row group sizes separately

Plan on small input row groups (the unit of chunking) and write the output through
`ParquetWriter.write_table(table, row_group_size=N)`, which re-chunks whatever it is handed, so the output
carries only its own metadata. For a wide nested schema the metadata is most of a small file: 133 shards
of one partition were 80 MiB, their data 0.8 MiB.

## For pyarrow and DuckDB, use one single-threaded process per core

One single-threaded process per core does better than threads: in each worker, set
`pa.set_cpu_count(threads_per_worker)` and use `use_threads=False` on parquet reads. Measured on a
62-core pod: 62 such processes averaged 47 cores, 62 threads averaged 27, and 31 two-threaded processes 32.
