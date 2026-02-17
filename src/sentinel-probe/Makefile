CC=g++
CFLAGS=-std=c++11 -Wno-multichar -fno-rtti
LDFLAGS=-lm -ldl -lpthread

# DeckLink SDK include path - override with: make SDK_PATH=/path/to/sdk/Linux/include
SDK_PATH?=/usr/include

sentinel-probe: SentinelProbe.cpp platform.cpp $(SDK_PATH)/DeckLinkAPIDispatch.cpp
	$(CC) -o sentinel-probe SentinelProbe.cpp platform.cpp $(SDK_PATH)/DeckLinkAPIDispatch.cpp -I $(SDK_PATH) $(CFLAGS) $(LDFLAGS)

clean:
	rm -f sentinel-probe
