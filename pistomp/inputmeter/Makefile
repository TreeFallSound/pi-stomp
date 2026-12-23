CFLAGS ?= -O2

inputmeter: inputmeter.c
	$(CC) $(CFLAGS) -Wall -Wextra $(shell pkg-config --cflags jack) -o $@ $< $(LDFLAGS) $(shell pkg-config --libs jack) -lm
