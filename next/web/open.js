/* The first page of a window that Station opened. It keeps the words that let this browser in, for this address alone, and goes on. */
const it = document.querySelector("meta[name=station]");
localStorage.setItem("station", it.content);
localStorage.setItem("station files", it.dataset.files);
// The private access token stays on this origin. Only a public challenge
// travels to the HTTPS visit page and back in the technician's browser.
location.replace(it.dataset.visit || "/");
