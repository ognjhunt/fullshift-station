/* A clock of its own, as a worker. Browsers slow down the timers of a page behind another one, but not a worker's. */
setInterval(() => postMessage(0), 250);
