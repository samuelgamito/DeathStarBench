# Hotel Reservation

The application implements a hotel reservation service, build with Go and gRPC, and starting from the open-source project https://github.com/harlow/go-micro-services. The initial project is extended in several ways, including adding back-end in-memory and persistent databases, adding a recommender system for obtaining hotel recommendations, and adding the functionality to place a hotel reservation. 

<!-- ## Application Structure -->

<!-- ![Social Network Architecture](socialNet_arch.png) -->

Supported actions: 
* Get profile and rates of nearby hotels available during given time periods
* Recommend hotels based on user provided metrics
* Place reservations

## Pre-requirements
- Docker
- Docker-compose
- luarocks (apt-get install luarocks)
- luasocket (luarocks install luasocket)

## Running the hotel reservation application
### Before you start
- Install Docker and Docker Compose.
- Make sure exposed ports in docker-compose files are available
- Consider which platform you want to use (docker-compose/openshift/kubernetes)
    - Build the required images using the proper method
        - In case of Openshift => run the build script according to the readme.
        - In case of kubernetes => run the build script according to the readme.

### Running the containers
##### Docker-compose
Run `docker compose up -d` from this directory. Compose builds each application service from the shared Dockerfile and tags its image as `hotelreservation-local/<service>:dev`. MongoDB, Memcached, Consul and Jaeger use their upstream images. The frontend listens on `http://127.0.0.1:5001` and the Jaeger UI on `http://127.0.0.1:16686`.

The workload itself can be configured using optional enviroment variables. The available configuration items are:

- TLS: Environment variable TLS controls the TLS enablement of gRPC and HTTP communications of the microservices in hotelReservation.
    - TLS=0 or not set(default): No TLS enabled for gRPC and HTTP communication.
    - TLS=1: All the gRPC and HTTP communications will be protected by TLS, e.g. `TLS=1 docker compose up -d`.
    - TLS=<ciphersuite>: Use specified ciphersuite for TLS, e.g. `TLS=TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256 docker- ompose up -d`. The avaialbe cipher suite can be found at the file [options.go](tls/options.go#L21).

- GC: Environment variable GC controls the garbage collection target percentage of Golang runtime. The default value is 100. See [golang doc](https://pkg.go.dev/runtime/debug#SetGCPercent) for details.

- JAEGER_SAMPLE_RATIO: Compose defaults to `1` (100% sampling). Set `JAEGER_SAMPLE_RATIO` in the shell or Compose .env file to override it.

- MEMC_TIMEOUT: Environment variable MEMC_TIMEOUT controls the timeout value in seconds when communicating with memcached. Default is 2 seconds. We may need to increase this value in case of very high work loads.

- LOG_LEVEL: Environment variable LOG_LEVEL controls the log verbosity. Valid values are: ERROR, WARNING, INFO, TRACE, DEBUG. Default value is INFO.

Users may run `docker compose logs <service>` to check the corresponding configurations.

##### Openshift
Read the Readme file in Openshift directory.

##### Kubernetes
Read the Readme file in Kubernetes directory.

#### workload generation
```bash
../wrk2/wrk -D exp -t <num-threads> -c <num-conns> -d <duration> -L -s ./wrk2/scripts/hotel-reservation/mixed-workload_type_1.lua http://127.0.0.1:5001 -R <reqs-per-sec>
```

### Questions and contact

You are welcome to submit a pull request if you find a bug or have extended the application in an interesting way. For any questions please contact us at: <microservices-bench-L@list.cornell.edu>

### Experimental Rate.GetRates execution slot

Set `RATE_EXPERIMENTAL_SLOT=1` on the rate service to serialize GetRates
handlers through one slot per server process. By default the pilot is off.
The slot measures the lifetime of an admitted handler, including time spent
waiting for dependencies. CPU utilization and MongoDB or cache work that
continues after the handler returns are outside the measurement.

Each pilot log entry includes a UTC event_time, call_id and occupancy sampled
from the slot under its lock. Within one process, replay the entries in log
order from zero: admission adds one and release subtracts one. Arrival and
canceled leave the count unchanged. Compare the running count after each event
with occupancy; both should be zero or one. A canceled waiter never owns the
slot. An admitted call holds it until the handler exits, including on error.


### Retry pilot tools

The versioned experiment scripts are in `experiments/`. Generated run logs, reports, and figures are written under the Git-ignored `experiment-results/` directory.

Run 20 concurrent requests with `./experiments/run_retry_pilot.sh off` or `./experiments/run_retry_pilot.sh on`. Each request gets a unique X-Request-ID. Reconstruct all requests with `python3 experiments/reconstruct.py`. The raw shared service timeline is saved once, and each request folder links to it for global occupancy reconstruction. Generate publication figures with `uv run experiments/plot_results.py`. Python reports and figures are in English.

### Retry pilot figures

The plotting script writes four figures to the Git-ignored `experiment-results/figures/` directory. Each figure is exported as PDF, SVG, and PNG (300 DPI). Regenerate the source logs and tables before plotting:

```bash
python3 experiments/reconstruct.py
uv run experiments/plot_results.py
```

Each pilot invocation sends 20 concurrent HTTP requests, each with its own X-Request-ID. The reconstruction reports each request separately while rebuilding the shared Rate occupancy from the full service timeline. The first admitted attempt uses a synthetic 700 ms hold and a 500 ms Search timeout. These observations illustrate the mechanism and are not a statistical estimate.

#### Figure 1 — Attempt timeline

`fig01_attempt_timeline` shows each Rate attempt against time from the first Rate arrival. Blue marks admitted time before the Search timeout, red marks the synthetic period when the timed-out first attempt still holds the slot, and yellow marks time waiting for admission. In the original single-request ON example, T2 waited 182.32 ms. Its wait overlapped T1's slot hold for 181.85 ms.

#### Figure 2 — Slot occupancy validation

`fig02_occupancy_validation` compares the direct `occupancy` sample in Rate events with occupancy reconstructed from admission and release transitions. Arrival and cancellation during the wait do not change occupancy. The traces overlap, with all nine Rate events agreeing in the current pair of runs. Both values come from the same slot transitions, so this checks internal consistency rather than independent measurement accuracy.

#### Figure 3 — Concurrent demand and slot occupancy

`fig03_concurrent_demand` plots present attempts N(t), occupied slots O(t), and waiting attempts Q(t), where N(t) = O(t) + Q(t). In the original single-request ON example, peak presence is 2, peak occupancy is 1, and peak waiting is 1. The shaded interval highlights the time T2 waits while T1 retains the slot. In a 20-request batch, use the reconstructed per-request rows alongside the full shared timeline to examine interactions between logical requests. This distinguishes concurrent demand from occupied capacity.

#### Figure 4 — Cumulative slot time

`fig04_occupancy_breakdown` decomposes accumulated slot time into T1 occupancy before the timeout, T1's synthetic residual occupancy after the timeout, and T2 occupancy. The current totals are 701.35 ms for OFF and 710.55 ms for ON. T2 adds 9.67 ms of slot occupancy in ON. Its 182.32 ms waiting time is excluded because it does not hold the slot while waiting.

In the original single-request pair, application attempts at Rate rise from one to two, peak presence rises from one to two, and peak slot occupancy remains one. The synthetic delay influences the residual occupancy. Repeat runs under controlled conditions before drawing general conclusions from latency or occupancy differences.
