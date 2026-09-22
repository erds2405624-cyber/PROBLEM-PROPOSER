/**
 * CampusVoice - Google Form Webhook Integration Script
 * 
 * INSTRUCTIONS:
 * 1. Open your Google Form (or the linked Google Sheet).
 * 2. In Google Form: Click the 3 dots (top right) -> Script editor (or Extensions > Apps Script in Google Sheets).
 * 3. Delete any existing code and paste this entire file.
 * 4. Update the WEBHOOK_URL variable below with your Council Portal URL (e.g., http://your-server-ip:5000/api/webhook/google-form or your ngrok/domain URL).
 * 5. Click "Save" (Floppy icon).
 * 6. Set up the Trigger:
 *    - Click "Triggers" (alarm clock icon on the left menu).
 *    - Click "+ Add Trigger" (bottom right).
 *    - Choose which function to run: "onFormSubmit"
 *    - Select event source: "From form" (or "From spreadsheet")
 *    - Select event type: "On form submit"
 *    - Click "Save" and authorize permissions.
 * 7. Done! Every student response submitted to Google Forms will now instantly appear in your Student Council Dashboard.
 */

// CHANGE THIS TO YOUR HOSTED SERVER URL:
var WEBHOOK_URL = "http://127.0.0.1:5000/api/webhook/google-form";

function onFormSubmit(e) {
  try {
    var payload = {
      source: "Google Form",
      timestamp: new Date().toISOString(),
      student_name: "Anonymous",
      student_email: "",
      student_id: "",
      department: "General",
      year: "Unspecified",
      is_anonymous: false,
      category: "General / Other",
      urgency: "Medium",
      title: "",
      location: "",
      description: "",
      student_suggestion: ""
    };

    if (e && e.response) {
      // Triggered from Google Form
      var itemResponses = e.response.getItemResponses();
      payload.student_email = e.response.getRespondentEmail ? (e.response.getRespondentEmail() || "") : "";

      for (var i = 0; i < itemResponses.length; i++) {
        var item = itemResponses[i];
        var title = item.getItem().getTitle().toLowerCase().trim();
        var response = item.getResponse();

        if (Array.isArray(response)) {
          response = response.join(", ");
        }

        if (title.indexOf("name") !== -1) {
          payload.student_name = response;
        } else if (title.indexOf("email") !== -1) {
          payload.student_email = response;
        } else if (title.indexOf("student id") !== -1 || title.indexOf("roll") !== -1 || title.indexOf("reg") !== -1) {
          payload.student_id = response;
        } else if (title.indexOf("department") !== -1 || title.indexOf("branch") !== -1 || title.indexOf("major") !== -1) {
          payload.department = response;
        } else if (title.indexOf("year") !== -1 || title.indexOf("semester") !== -1) {
          payload.year = response;
        } else if (title.indexOf("anonymous") !== -1 || title.indexOf("confidential") !== -1) {
          payload.is_anonymous = (String(response).toLowerCase().indexOf("yes") !== -1);
        } else if (title.indexOf("category") !== -1 || title.indexOf("type of problem") !== -1 || title.indexOf("domain") !== -1) {
          payload.category = response;
        } else if (title.indexOf("urgency") !== -1 || title.indexOf("priority") !== -1 || title.indexOf("severity") !== -1) {
          payload.urgency = response;
        } else if (title.indexOf("title") !== -1 || title.indexOf("subject") !== -1 || title.indexOf("brief") !== -1) {
          payload.title = response;
        } else if (title.indexOf("location") !== -1 || title.indexOf("venue") !== -1 || title.indexOf("block") !== -1 || title.indexOf("room") !== -1) {
          payload.location = response;
        } else if (title.indexOf("description") !== -1 || title.indexOf("detail") !== -1 || title.indexOf("problem") !== -1 || title.indexOf("issue") !== -1) {
          payload.description = response;
        } else if (title.indexOf("suggestion") !== -1 || title.indexOf("solution") !== -1 || title.indexOf("idea") !== -1) {
          payload.student_suggestion = response;
        }
      }
    } else if (e && e.namedValues) {
      // Triggered from Google Sheets linked to Form
      var nv = e.namedValues;
      for (var key in nv) {
        var k = key.toLowerCase();
        var val = nv[key][0];
        if (k.indexOf("name") !== -1) payload.student_name = val;
        else if (k.indexOf("email") !== -1) payload.student_email = val;
        else if (k.indexOf("student id") !== -1 || k.indexOf("roll") !== -1) payload.student_id = val;
        else if (k.indexOf("department") !== -1) payload.department = val;
        else if (k.indexOf("year") !== -1) payload.year = val;
        else if (k.indexOf("category") !== -1) payload.category = val;
        else if (k.indexOf("urgency") !== -1) payload.urgency = val;
        else if (k.indexOf("title") !== -1 || k.indexOf("subject") !== -1) payload.title = val;
        else if (k.indexOf("location") !== -1) payload.location = val;
        else if (k.indexOf("description") !== -1 || k.indexOf("problem") !== -1) payload.description = val;
        else if (k.indexOf("suggestion") !== -1) payload.student_suggestion = val;
      }
    }

    // Fallback if title is empty
    if (!payload.title && payload.description) {
      payload.title = payload.description.substring(0, 60) + (payload.description.length > 60 ? "..." : "");
    }

    // Send HTTP POST request to Student Council Dashboard
    var options = {
      method: "post",
      contentType: "application/json",
      payload: JSON.stringify(payload),
      muteHttpExceptions: true
    };

    var res = UrlFetchApp.fetch(WEBHOOK_URL, options);
    Logger.log("Webhook Response: " + res.getContentText());
  } catch (err) {
    Logger.log("Error in onFormSubmit: " + err.toString());
  }
}
