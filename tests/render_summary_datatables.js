/**
 * Draw one summary response with the jQuery and DataTables files the
 * summary page loads. Prints JSON: whether the payload became live
 * elements, and the text the cells show.
 *
 * Usage: node render_summary_datatables.js <html-file> <ajax-json-file> <jquery> <datatables> [buttons] [buttons-html5]
 */
const fs = require('fs');
const {JSDOM} = require('jsdom');

const html = fs.readFileSync(process.argv[2], 'utf8');
const ajaxBody = fs.readFileSync(process.argv[3], 'utf8');
const jquerySrc = fs.readFileSync(process.argv[4], 'utf8');
const dataTablesSrc = fs.readFileSync(process.argv[5], 'utf8');
const buttonsSrc = process.argv[6] ? fs.readFileSync(process.argv[6], 'utf8') : '';
const buttonsHtml5Src = process.argv[7] ? fs.readFileSync(process.argv[7], 'utf8') : '';

const dom = new JSDOM(html, {
  url: 'http://lims.test/lab/core/summary/sample_note/',
  runScripts: 'dangerously',
  pretendToBeVisual: true,
});
const {window} = dom;
window.eval(jquerySrc);
window.eval(dataTablesSrc);
if (buttonsSrc) {
  window.eval(buttonsSrc);
}
if (buttonsHtml5Src) {
  window.eval(buttonsHtml5Src);
}

function XHR() {}
XHR.prototype.open = function () {};
XHR.prototype.setRequestHeader = function () {};
XHR.prototype.getAllResponseHeaders = function () {
  return 'content-type: application/json\r\n';
};
XHR.prototype.send = function () {
  this.readyState = 4;
  this.status = 200;
  this.responseText = ajaxBody;
  const self = this;
  setTimeout(function () {
    if (self.onreadystatechange) {
      self.onreadystatechange();
    }
  }, 0);
};
window.XMLHttpRequest = XHR;

const $ = window.jQuery;
const table = $('.summary_table').DataTable({
  deferRender: true,
  order: [],
  autoWidth: false,
  scrollX: true,
  ajax: {
    url: 'ajax',
    data: function (d) { d.search = window.location.search; },
  },
  dom: "<'row'<'col-md-6'B><'col-md-6'f>><'row'<'col-md-12't>><'row'<'col-md-12'i>><'row'<'col-md-6'l><'col-md-6'p>>",
  buttons: buttonsSrc ? ['csv'] : [],
  lengthMenu: [[10, 25, 50, 100, -1], [10, 25, 50, 100, 'All']],
});

function report() {
  const doc = window.document;
  const body = doc.querySelector('.dt-scroll-body')
    || doc.querySelector('.dataTables_scrollBody')
    || doc.querySelector('.summary_table');
  const live = body ? body.querySelectorAll('img, svg, script') : [];
  const anchors = body ? Array.from(body.querySelectorAll('a')).map(function (a) {
    return {text: a.textContent, html: a.outerHTML};
  }) : [];
  process.stdout.write(JSON.stringify({
    rows: table.rows().count(),
    live: live.length,
    text: body ? body.textContent : '',
    anchors: anchors,
  }));
  process.exit(0);
}

let tries = 0;
const timer = setInterval(function () {
  tries += 1;
  if (table.rows().count() > 0 || tries > 50) {
    clearInterval(timer);
    report();
  }
}, 20);
