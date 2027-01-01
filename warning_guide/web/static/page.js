// A page that stays open gets old without anybody noticing. Everything else works without this.
(function () {
  var notice = document.getElementById("open-long");
  var opened = Date.now();
  setInterval(function () {
    notice.hidden = Date.now() - opened < notice.dataset.after * 1000;
  }, 10000);
})();
