CFLAGS ?= -O2

inputmeter: inputmeter.c input_peak.h peak_frame.h
	$(CC) $(CFLAGS) -Wall -Wextra $(shell pkg-config --cflags jack) -o $@ $< $(LDFLAGS) $(shell pkg-config --libs jack) -lm
