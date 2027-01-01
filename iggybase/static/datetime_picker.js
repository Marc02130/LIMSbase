// Vanilla Calendar Pro 3.4.3 on date-only and date-time fields.
// Date-only fields keep submitting YYYY-MM-DD. Date-time fields submit
// YYYY-MM-DD HH:MM:SS; the time editor is hours and minutes, so seconds are ':00'.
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

    function writeDateValue( input, calendar ) {
        var date = selectedDate( calendar );
        if ( !date ) {
            return;
        }
        input.value = date;
        if ( $ ) {
            $( input ).trigger( 'change' );
        }
    }

    function writeDateTimeValue( input, calendar ) {
        var date = selectedDate( calendar );
        if ( !date ) {
            return;
        }
        input.value = date + ' ' + toTwentyFourHour( selectedTime( calendar ) ) + ':00';
        if ( $ ) {
            $( input ).trigger( 'change' );
        }
    }

    function initPickers( root, selector, withTime ) {
        if ( !window.VanillaCalendarPro || !window.VanillaCalendarPro.Calendar ) {
            return;
        }
        var Calendar = window.VanillaCalendarPro.Calendar;
        var scope = root && root.querySelectorAll ? root : document;
        var nodes = scope.querySelectorAll( selector );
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
                onChangeToInput: function ( self ) {
                    if ( withTime ) {
                        writeDateTimeValue( input, self );
                    } else {
                        writeDateValue( input, self );
                    }
                }
            };
            if ( withTime ) {
                options.selectionTimeMode = 24;
            }
            if ( existing ) {
                options.selectedDates = [ existing.date ];
                options.selectedYear = parseInt( existing.date.slice( 0, 4 ), 10 );
                options.selectedMonth = parseInt( existing.date.slice( 5, 7 ), 10 ) - 1;
                if ( withTime ) {
                    options.selectedTime = existing.time;
                }
            }
            var calendar = new Calendar( input, options );
            calendar.init();
        } );
    }

    window.initDatePickers = function ( root ) {
        initPickers( root, '.datepicker', false );
    };

    window.initDateTimePickers = function ( root ) {
        initPickers( root, '.datetimepicker', true );
    };

    if ( $ ) {
        $( function () {
            window.initDatePickers( document );
            window.initDateTimePickers( document );
        } );
    }
} )( window, window.jQuery );
