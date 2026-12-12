"""Comparing the source and destination assessment reports."""

import logging

import pandas as pd


# Compare the two assessments CSV files
def compare_csv_files(file1, file2):
    """
    Compare two CSV files and log whether they are equal or not.

    Args:
        file1 (str): The path to the first CSV file.
        file2 (str): The path to the second CSV file.
    """
    # Read the CSV files into pandas DataFrames
    assessment2 = pd.read_csv(file1)
    assessment3 = pd.read_csv(file2)

    # Check if the DataFrames are equal
    if assessment2.equals(assessment3):
        logging.info("VALIDATION SUCCESSFUL!")
    else:
        logging.error(
            "VALIDATION FAILED - Source & Destination folder counts do not match."
        )
        print("ERROR: VALIDATION FAILED!")
