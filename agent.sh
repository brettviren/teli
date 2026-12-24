#!/bin/bash
bwrap-cwd -p claude-pro -b ~/.config \
          -b ~/dev/per \
          -b ~/dev/dee \
          -b ~/dev/clones \
          -b ~/dev/mygits \
          -b ~/dev/tools \
          -b ~/dev/dots \
          -b ~/scripts

