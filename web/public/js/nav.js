// Section jump bar (home page): highlight the section in view. Proof strip: real figures from provenance.json.
(function () {
  var bar = document.querySelector('.subnav__inner');
  if (bar && 'IntersectionObserver' in window) {
    var links = [].slice.call(bar.querySelectorAll('a[href^="#"]')), byId = {};
    links.forEach(function (a) { var id = a.getAttribute('href').slice(1); if (document.getElementById(id)) byId[id] = a; });
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        if (!e.isIntersecting) return;
        links.forEach(function (a) { a.removeAttribute('aria-current'); });
        var a = byId[e.target.id];
        if (a) { a.setAttribute('aria-current', 'true'); bar.scrollLeft = Math.max(0, a.offsetLeft - 24); }
      });
    }, { rootMargin: '-130px 0px -65% 0px' });
    Object.keys(byId).forEach(function (id) { io.observe(document.getElementById(id)); });
  }
  var fact = document.getElementById('proofFact');
  if (fact && window.fetch) {
    fetch('./data/provenance.json').then(function (r) { return r.ok ? r.json() : null; }).then(function (d) {
      if (!d || !d.span || !d.thermal) return;
      fact.textContent = d.span.days + ' days of daily satellite pulls on the public record, ' + d.thermal.nights_recorded + ' night passes recorded.';
    }).catch(function () {});
  }
})();
