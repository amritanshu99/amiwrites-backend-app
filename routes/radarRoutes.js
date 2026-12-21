const router = require("express").Router();
const authenticate = require("../middleware/authMiddleware");
const { publicWriteRateLimiter } = require("../middleware/rateLimiters");
const RadarProfile = require("../models/RadarProfile");
const { validateChange, applyChange, view } = require("../utils/radarProfile");

router.use((req, res, next) => {
  res.set("Cache-Control", "private, no-store");
  next();
}, authenticate);

router.get("/me", async (req, res) => {
  const profile = await RadarProfile.findById(req.user.id).lean();
  return res.json(view(profile));
});

router.patch("/me", publicWriteRateLimiter, async (req, res, next) => {
  const change = validateChange(req.body);
  if (!change) return res.status(400).json({ message: "Invalid Radar preference." });

  try {
    const profile = (await RadarProfile.findById(req.user.id)) ||
      new RadarProfile({ _id: req.user.id });
    if (view(profile).version !== change.version) return res.status(409).json(view(profile));

    const updated = applyChange(view(profile), change);
    if (!updated) return res.status(422).json({ message: "Remove a bookmark before saving more than 60 projects." });
    profile.set(updated);
    await profile.save();
    return res.json(view(profile));
  } catch (err) {
    // Includes a simultaneous first save from two devices.
    if (err.name === "VersionError" || err.code === 11000) {
      return res.status(409).json(view(await RadarProfile.findById(req.user.id).lean()));
    }
    return next(err);
  }
});
module.exports = router;
