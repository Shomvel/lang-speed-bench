# Java: HotSpot and GraalVM Native Image (separate diagnostic)

Revision `6cadc61eb7eacba318e70ad83c0512a2b00990f9`. One JAR, two launchers, 6 GiB heap limits. 2 discarded warmups and 30 position-balanced rounds per case. Each file measurement starts a fresh process. HTTP uses fresh servers for throughput and latency; p99 is the median batch p99 in µs.

Building the 87,346-byte JAR took 1.280 s. Native Image took another 28.123 s (1223.4 MiB peak RSS), producing a 16,189,704-byte ELF. The JAR excludes the JVM.

Median process launch through exit for `--build-id` on CPU 2: 33.808 ms (JVM), 3.593 ms (native). Includes the wrapper, output capture and Python launcher overhead with warm file caches.

Cells show medians. Ratios above 1 favor Native Image. A flag replaces the ratio when the runtime-v1 stability checks fail. The numbers here are independent of the ten-build run.

| Case | Unit | JVM | Native | Native / JVM speed or flags | JVM / native peak MiB |
|---|---|---:|---:|---:|---:|
| zlib/silesia | ms | 1,820.52 | 1,927.69 | 0.94× | 255.2 / 198.5 |
| zlib/synthetic | ms | 149.10 | 36.95 | split, spread | 55.6 / 22.0 |
| jq/access/name/1t | ms | 307.65 | 84.48 | 3.63× | 74.1 / 38.9 |
| jq/access/name/4t | ms | 130.63 | 24.89 | 5.24× | 204.5 / 68.9 |
| jq/access/select/1t | ms | 357.85 | 104.22 | 3.42× | 80.5 / 44.1 |
| jq/access/select/4t | ms | 177.56 | 30.13 | spread | 212.6 / 75.0 |
| jq/access/compact/1t | ms | 349.35 | 137.63 | 2.52× | 97.1 / 61.7 |
| jq/access/compact/4t | ms | 158.70 | 38.94 | spread | 228.9 / 93.1 |
| jq/mixed/name/1t | ms | 103.62 | 16.41 | 6.33× | 45.8 / 14.5 |
| jq/mixed/name/4t | ms | 76.78 | 7.94 | split, spread | 170.1 / 45.6 |
| jq/mixed/select/1t | ms | 124.04 | 20.58 | 6.02× | 48.3 / 16.1 |
| jq/mixed/select/4t | ms | 82.29 | 8.56 | 9.60× | 172.6 / 46.6 |
| jq/mixed/compact/1t | ms | 121.51 | 24.03 | 5.07× | 49.9 / 17.6 |
| jq/mixed/compact/4t | ms | 83.84 | 9.75 | split | 176.1 / 48.1 |
| jq/entries/compact/1t | ms | 170.27 | 36.31 | 4.70× | 63.3 / 29.9 |
| jq/entries/entries/1t | ms | 168.36 | 36.01 | 4.68× | 63.0 / 29.5 |
| jq/twitter/compact/1t | ms | 88.06 | 10.53 | split, spread | 46.9 / 15.4 |
| jq/citm_catalog/compact/1t | ms | 100.00 | 16.90 | 5.93× | 54.0 / 22.6 |
| jq/canada/compact/1t | ms | 119.29 | 24.76 | 4.81× | 60.5 / 27.8 |
| http/plaintext/1w | req/s | 1,074,944.00, p99 8614.2 | 642,280.00, p99 1799.0 | tail | 52.3 / 15.9 |
| http/json/1w | req/s | 1,006,584.00, p99 8158.6 | 588,160.00, p99 1947.9 | tail | 52.2 / 15.7 |
| http/health/1w | req/s | 42,486.50, p99 45.7 | 46,414.50, p99 28.6 | 1.09× | 54.6 / 23.1 |
| http/plaintext/4w | req/s | 4,377,528.00, p99 6400.8 | 2,598,768.00, p99 869.6 | tail | 209.1 / 62.6 |
| http/json/4w | req/s | 3,976,424.00, p99 6596.6 | 2,308,032.00, p99 989.5 | tail | 212.4 / 62.3 |
| http/health/4w | req/s | 33,061.00, p99 52.6 | 36,067.00, p99 35.2 | split, tail | 183.5 / 61.9 |
| btree/ycsb10m-u64 | ms | 8,577.06 | 10,572.65 | 0.81× | 565.9 / 462.8 |
| btree/ycsb10m-key16 | ms | 10,583.26 | 12,664.79 | 0.84× | 730.3 / 626.6 |
| bfs/rmat20-1t | ms | 644.58 | 575.52 | 1.12× | 481.2 / 382.9 |
| bfs/rmat20-4t | ms | 617.02 | 491.82 | spread | 493.6 / 383.2 |
| raster2d/tiger | ms | 139.09 | 54.48 | 2.55× | 50.6 / 18.6 |
| cdcl-sat/3col120_5_2 | ms | 464.79 | 254.73 | 1.83× | 45.7 / 10.9 |
| cdcl-sat/3col160_5_6 | ms | 289.49 | 135.65 | 2.14× | 45.2 / 10.9 |
| cdcl-sat/3col60_5_9 | ms | 51.67 | 5.84 | 9.07× | 40.9 / 10.6 |
| mini-wasm/coremark | ms | 303.69 | 113.25 | spread | 49.0 / 13.3 |
| mini-sql/tpch | ms | 731.29 | 192.76 | 3.78× | 196.9 / 103.4 |
| mini-uv/crates-10k | ms | 615.52 | 409.23 | 1.50× | 186.5 / 145.7 |
