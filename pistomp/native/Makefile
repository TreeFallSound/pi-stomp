CFLAGS ?= -O2
JACK_CFLAGS := $(shell pkg-config --cflags jack 2>/dev/null)
JACK_LIBS := $(or $(shell pkg-config --libs jack 2>/dev/null),-ljack)
CLIENTS := bin/inputmeter bin/compmeter bin/metronome bin/tuner

all: $(CLIENTS)

bin/metronome: click.c
bin/tuner: pitch.c

# -O3 vectorises the FFT; gcc's -O2 does not.
$(CLIENTS): bin/%: %.c client.c $(wildcard *.h)
	@mkdir -p bin
	$(CC) $(CFLAGS) -O3 -Wall -Wextra $(JACK_CFLAGS) -o $@ $(filter %.c,$^) $(LDFLAGS) $(JACK_LIBS) -lm

.PHONY: all
