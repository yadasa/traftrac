# Tracking decisions

The immediate problem was a visible person receiving new IDs after short detection gaps.
The old browser preview also drew each new box directly, making small detection changes
look like jumps. These are separate problems: identity association and display motion.

## Association and occlusion

[ByteTrack](https://arxiv.org/abs/2110.06864) associates lower-confidence detections as well
as strong ones to recover occluded objects. Traftrac retains the existing ByteTrack option
and its low detection threshold.

[BoT-SORT](https://arxiv.org/abs/2206.14651) combines motion and appearance association.
The new live default is Trackers' BoT-SORT implementation with a three-second lost-track
buffer and a lightweight torso-color encoder. Camera-motion compensation is disabled
for fixed entrance cameras. The encoder uses HSV color histograms from the torso region;
it is not a trained person re-identification model and does not inspect faces.

A second continuity step matches fragmented raw tracker IDs to recently lost tracks using
position, overlap, and torso-color similarity for up to five seconds. Assignment is one-to-one:
simultaneous detections cannot share the same output ID. Descriptors stay in memory for
this short interval and are not written to the database. Similar clothing, strong lighting
changes, and long disappearances remain difficult. Stable labels do not establish identity.

[Deep SORT](https://arxiv.org/abs/1703.07402) supports the case for appearance-assisted
association, but its learned descriptor and published results are not results for this
histogram implementation. A learned encoder is a candidate to evaluate on representative
entrance footage rather than assume it will help.
[OC-SORT](https://arxiv.org/abs/2203.14360) is another candidate for an observation-based
occlusion recovery comparison. It has not been integrated in this release.

## Smooth display, observed crossings

The overlay now uses an adaptive filter based on the
[One Euro filter](https://gery.casiez.net/1euro/), followed by a damped display spring.
It reduces stationary jitter while responding faster to movement. Extrapolation is limited
to 90 ms and boxes expire after 550 ms without an update. This affects presentation only.
The crossing gate receives measured detections, never a predicted display position.
Boxes clipped at the bottom of the image do not supply a reliable observed foot point
and are excluded from crossing probes while remaining visible in the overlay.

## People together and overlapping cameras

[WILDTRACK](https://openaccess.thecvf.com/content_cvpr_2018/html/Chavdarova_WILDTRACK_A_Multi-Camera_CVPR_2018_paper.html)
uses synchronized, calibrated views of a common area. It supports designing complementary
views with a shared coordinate system rather than adding independent camera counters.
[MVDet](https://arxiv.org/abs/2007.07247) projects learned features into a ground-plane
representation. Traftrac does not implement MVDet: its prototype maps detected foot points
with an [OpenCV homography](https://docs.opencv.org/4.13.0/d9/dab/tutorial_homography.html)
and performs geometric association.

Each cross-view cluster can contain at most one observation from each camera. Hungarian
assignment matches clusters and ongoing world tracks one-to-one. Close followers therefore
remain eligible for separate crossings; there is no shared cooldown that discards a crowd.
Aliases help preserve associations, while spatial and timestamp limits exclude implausible
matches. Repeated cached frames cannot confirm a crossing. Configured stream delays align
bounded geometry histories, and stale views are excluded.

Synthetic tests cover side-by-side people, close followers, one-view occlusion, stale frames,
delay alignment, and separate doors. A two-copy CAVIAR recording test produced 4 entries,
2 exits, and an ending estimate of 2, without doubling the totals. This is a regression result,
not an accuracy estimate or evidence from two distinct physical viewing angles.

The next useful evidence is manually labeled footage from the intended installation,
including busy arrivals, both directions at once, children, mobility aids, and changing light.
Measure identity switches, missed/extra crossings, and occupancy drift separately.
