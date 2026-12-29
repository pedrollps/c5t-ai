; Practice sanity rules for the eCVT re-engage (CLIPS). INVENTED limits, locked by sha256.
; Facts in: (sample (t) (cmd) (state) (belt)) per trace row, (limit (name) (value)).
; Facts out: (finding (rule) (t) (severity fail|warn) (text)).

(defrule late-reengage
  "DRIVE was requested and the clutch engaged later than the deadline"
  (limit (name deadline_s) (value ?d))
  (sample (t ?t0) (cmd DRIVE) (state OPEN) (first-of-request yes))
  (sample (t ?t1&:(> ?t1 ?t0)) (cmd DRIVE) (state ENGAGED) (first-engaged yes))
  (not (sample (t ?tx&:(> ?tx ?t0)&:(< ?tx ?t1)) (first-of-request yes)))
  (test (> (- ?t1 ?t0) ?d))
  =>
  (assert (finding (rule late-reengage) (t ?t1) (severity fail)
                   (text (format nil "re-engaged %.3f s after the request, %.3f s late"
                                 (- ?t1 ?t0) (- ?t1 ?t0 ?d))))))

(defrule engaged-in-neutral
  "The clutch is engaged while NEUTRAL is commanded"
  (sample (t ?t) (cmd NEUTRAL) (state ENGAGED))
  =>
  (assert (finding (rule engaged-in-neutral) (t ?t) (severity fail)
                   (text "clutch engaged while NEUTRAL is commanded"))))

(defrule hot-belt
  "Belt temperature above the limit while engaged"
  (limit (name belt_max_c) (value ?m))
  (sample (t ?t) (state ENGAGED) (belt ?b&:(> ?b ?m)))
  =>
  (assert (finding (rule hot-belt) (t ?t) (severity warn)
                   (text (format nil "belt at %d C while engaged, limit %d C" ?b ?m)))))
