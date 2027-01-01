// Loaded after buttons.html5 so every summary CSV button uses these options.
// A spreadsheet runs a cell whose text starts with =, +, - or @ (or the
// full-width forms) as a formula, so that text gets a leading single quote.
// A plain number such as -1.5 is left as is.
( function( $ ) {
    var csv = ($.fn.dataTable && $.fn.dataTable.ext && $.fn.dataTable.ext.buttons
        && $.fn.dataTable.ext.buttons.csvHtml5)
        || (window.DataTable && DataTable.ext && DataTable.ext.buttons
        && DataTable.ext.buttons.csvHtml5);
    if (!csv) {
        return;
    }
    var decoder = document.createElement('textarea');
    var formulaStart = /^[=+\-@\uff1d\uff0b\uff0d\uff20]/;
    var plainNumber = /^[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d+)?$/;

    // The Buttons default formatter strips tags, trims, flattens newlines and
    // decodes entities. A custom formatter replaces it, so it repeats those
    // steps before the check.
    var safeCell = function (data) {
        if (typeof data !== 'string') {
            return data;
        }
        var str = data.replace(/<[^>]*>/g, '')
            .replace(/^\s+|\s+$/g, '')
            .replace(/\n/g, ' ');
        decoder.innerHTML = str;
        str = decoder.value;
        var stripped = str.replace(/^\s+/, '');
        if (!plainNumber.test(stripped) && formulaStart.test(stripped)) {
            return "'" + str;
        }
        return str;
    };

    csv.exportOptions = $.extend(true, {}, csv.exportOptions, {
        format: {
            header: safeCell,
            body: safeCell,
            footer: safeCell
        }
    });
} )( jQuery );
