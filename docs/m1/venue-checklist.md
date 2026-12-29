# Before a venue pilot

**Capture:** one clean overhead recording and, if possible, one side recording from the same moment.

- [ ] Overhead feed has no cuts, graphics, replays or audience shots
- [ ] All six pockets and the whole table are visible, and the camera does not move
- [ ] 1080p, at least 30 frames per second, exposure and focus locked
- [ ] A clap or light flash visible in both feeds at the start and end, to measure skew
- [ ] At least one full rack, including lineup, lift and break
- [ ] Known examples, noted with times: scratch, ball left on the lip, rattle, foul 9, safety
- [ ] Player consent for recording and for any training use
- [ ] A written note of which parts may be used for development and which stay sealed

**Check on the match-night PC**

- [ ] PyTorch loads and `python -m pytest` passes
- [ ] Desk plus OBS for one hour: frame rate, dropped stream frames, GPU, memory, temperature
- [ ] Analysis stays above 5 frames per second. Below that the desk pauses camera calls. Score by hand
- [ ] Repeat in the dimmest light used on a match night. Note how often the desk asks "1 or 9?"
- [ ] Time from ball drop to call on screen
- [ ] **Find cameras** shows every camera while OBS is running, and the stream does not drop
- [ ] The setup check is green or amber, and its picture size and speed match the camera's own settings
- [ ] Unplug and reconnect each camera. **Change source** gets the match going again
- [ ] Compare every camera call with a person's score sheet. Count wrong, missed and extra calls
- [ ] House rules signed off by the person responsible
- [ ] Broadcast page looks right inside OBS

## Venue network (step 4)

- [ ] Encrypted, or on a network spectators cannot join
- [ ] Firewall allows only the chosen devices
- [ ] A phone on mobile data cannot open the desk address
- [ ] A phone that was not let in sees only the request page
- [ ] The real tablet confirms a call, and the record names its operator
- [ ] Every operator has their own PIN and signs out after the match
