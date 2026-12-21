const mongoose = require("mongoose");

const item = new mongoose.Schema({
  id: String, title: String, url: String, topic: String, published: Number,
  summary: String, points: Number, comments: Number, embedding: String,
  saved: Boolean, vote: Number,
}, { _id: false });

// One bounded document per account. Use the verified account id as the unique key.
const profile = new mongoose.Schema({
  _id: { type: mongoose.Schema.Types.ObjectId, ref: "User", required: true },
  interests: { type: [String], default: [] },
  entries: { type: [item], default: [] },
}, { optimisticConcurrency: true, timestamps: true });

module.exports = mongoose.model("RadarProfile", profile);
