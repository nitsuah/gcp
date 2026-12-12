"""Constants shared by gcp.copy_folder and the gcp.copier modules."""


# Define API scopes
SCOPES = [
    "https://www.googleapis.com/auth/drive",
    "https://www.googleapis.com/auth/drive.metadata.readonly",
]

# Environment variables
CLIENT_ID_ENV_VAR = "GOOGLE_DRIVE_CLIENT_ID_FILE"
SOURCE_FOLDER_ID_ENV_VAR = "GOOGLE_DRIVE_SOURCE_FOLDER_ID"
DESTINATION_FOLDER_ID_ENV_VAR = "GOOGLE_DRIVE_DESTINATION_FOLDER_ID"

# Script Constants
MISSING_ENVAR_TXT = "Missing environment variable for"
MIME_FOLDER = "application/vnd.google-apps.folder"
DEFAULT_PROGRESS_LOG_EVERY = 25
DEFAULT_MAX_BACKOFF = 60.0
DEFAULT_WORKERS = 1

# Directories and filenames
OUTPUTS_DIRECTORY = "./outputs/"

# Permission roles that are never mirrored: ownership cannot be transferred by
# granting a permission (Drive requires a separate ownership-transfer flow), so
# mirroring an "owner" role onto the destination file/folder would just fail.
NON_MIRRORABLE_ROLES = {"owner"}

# Log format used when initializing the file handler in main()
LOG_FILE_FORMAT = (
    "%(asctime)s %(levelname)s %(message)s %(filename)s %(funcName)s %(lineno)d"
)
