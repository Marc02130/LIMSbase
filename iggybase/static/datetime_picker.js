// Vanilla Calendar Pro 3.4.3 on every .datetimepicker field.
// The form parser stores '%Y-%m-%d %H:%M:%S'. The time editor is hours and
// minutes, so a chosen value is written with seconds ':00'.
( function ( window, $ ) {
    function pad( value ) {
        value = String( value );
        return value.length < 2 ? '0' + value : value;
    }

    function parseExisting( value ) {
        if ( !value ) {
            return null;
        }
        var match = String( value ).match(
            /^(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?)?/
        );
        if ( !match ) {
            return null;
        }
        return {
            date: match[ 1 ],
            time: pad( match[ 2 ] || '00' ) + ':' + pad( match[ 3 ] || '00' )
        };
    }

    function selectedDate( calendar ) {
        var dates = ( calendar.context && calendar.context.selectedDates )
            || calendar.selectedDates
            || [];
        return dates[ 0 ];
    }

    function selectedTime( calendar ) {
        return ( calendar.context && calendar.context.selectedTime )
            || calendar.selectedTime
            || '00:00';
    }

    function toTwentyFourHour( time ) {
        var text = String( time || '00:00' );
        var ampm = text.match( /\b(AM|PM)\b/i );
        var parts = text.replace( /\s*(AM|PM)\s*$/i, '' ).split( ':' );
        var hours = parseInt( parts[ 0 ] || '0', 10 );
        var minutes = parseInt( String( parts[ 1 ] || '0' ).replace( /\D/g, '' ) || '0', 10 );
        if ( ampm ) {
            if ( /pm/i.test( ampm[ 1 ] ) && hours < 12 ) {
                hours += 12;
            }
            if ( /am/i.test( ampm[ 1 ] ) && hours === 12 ) {
                hours = 0;
            }
        }
        return pad( hours ) + ':' + pad( minutes );
    }

    function writeValue( input, calendar ) {
        var date = selectedDate( calendar );
        if ( !date ) {
            return;
        }
        input.value = date + ' ' + toTwentyFourHour( selectedTime( calendar ) ) + ':00';
        if ( $ ) {
            $( input ).trigger( 'change' );
        }
    }

    window.initDateTimePickers = function ( root ) {
        if ( !window.VanillaCalendarPro || !window.VanillaCalendarPro.Calendar ) {
            return;
        }
        var Calendar = window.VanillaCalendarPro.Calendar;
        var scope = root && root.querySelectorAll ? root : document;
        var nodes = scope.querySelectorAll( '.datetimepicker' );
        Array.prototype.forEach.call( nodes, function ( input ) {
            if ( input.dataset.vcInit === '1' ) {
                return;
            }
            if ( input.readOnly || input.disabled ) {
                return;
            }
            input.dataset.vcInit = '1';
            var existing = parseExisting( input.value );
            var options = {
                inputMode: true,
                selectionTimeMode: 24,
                onChangeToInput: function ( self ) {
                    writeValue( input, self );
                }
            };
            if ( existing ) {
                options.selectedDates = [ existing.date ];
                options.selectedTime = existing.time;
            }
            var calendar = new Calendar( input, options );
            calendar.init();
        } );
    };

    if ( $ ) {
        $( function () {
            window.initDateTimePickers( document );
        } );
    }
} )( window, window.jQuery );
