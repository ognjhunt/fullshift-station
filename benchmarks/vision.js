// Benchmark only the fixed-view check, reusing the two trusted photos as a real shift does.
async ({ samples, camera, threaded }) => {
  const { hides, prepare } = await import("/sight.js");
  const picture = async (scene, offset=0) => {
    bench.shift[camera] = [offset, 0];
    const image = new Image();
    image.src = "data:image/jpeg;base64," + bench.photo(camera, scene);
    await image.decode();
    return image;
  };
  const a = await picture("start"), b = await picture("done"), init = performance.now();
  const before = prepare(a), after = prepare(b);
  const trust_ms = performance.now() - init;
  const trials = [], worker = threaded && (await import("/drift.js")).drift();
  for (let i = 0; i < samples; i++) {
    // Ordinary scenes, translations with stationary sensor texture and a lens in darkness.
    const scene = ["done", "one left", "start", "fallen", "done", "start", "dark"][i%7];
    const offset = [0, 0, 0, 12, 350, -580, 0][i%7];
    if (scene === "dark") bench.dark.add(camera); else bench.dark.delete(camera);
    const frame = await picture(scene, offset), started = performance.now();
    const current = worker ? worker.check("side", [before, after], frame) : prepare(frame);
    const processed = performance.now();
    const hidden = worker ? await current : hides(before, after, current), finished = performance.now();
    trials.push({scene, offset, hidden, prepare_ms:processed-started, check_ms:finished-processed,
                 main_ms:(worker ? processed : finished)-started, total_ms:finished-started});
  }
  if (worker) worker.close();
  return {trust_ms, trials, threaded};
}
