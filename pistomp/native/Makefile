CFLAGS ?= -O2
JACK_CFLAGS := $(shell pkg-config --cflags jack 2>/dev/null)
JACK_LIBS := $(or $(shell pkg-config --libs jack 2>/dev/null),-ljack)
CLIENTS := bin/inputmeter bin/compmeter bin/metronome bin/tuner bin/eq

all: $(CLIENTS)

# The emulator has no EQ, so it doesn't need lilv.
emulator: $(filter-out bin/eq,$(CLIENTS))

bin/metronome: click.c
bin/tuner: pitch.c
bin/eq: JACK_CFLAGS += $(shell pkg-config --cflags lilv-0)
bin/eq: LDLIBS += $(shell pkg-config --libs lilv-0)

# -O3 vectorises the FFT; gcc's -O2 does not.
$(CLIENTS): bin/%: %.c client.c $(wildcard *.h)
	@mkdir -p bin
	$(CC) $(CFLAGS) -O3 -Wall -Wextra $(JACK_CFLAGS) -o $@ $(filter %.c,$^) $(LDFLAGS) $(JACK_LIBS) $(LDLIBS) -lm

.PHONY: all emulator
