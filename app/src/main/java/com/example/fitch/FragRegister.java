package com.example.fitch;

import android.os.Bundle;
import android.text.TextUtils;
import android.util.Patterns;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;
import androidx.navigation.NavOptions;
import androidx.navigation.Navigation;

import com.google.android.material.textfield.TextInputLayout;

import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;

public class FragRegister extends Fragment {

    private TextInputLayout tilDisplayName, tilEmail, tilPassword, tilConfirmPassword;
    private EditText etDisplayName, etEmail, etPassword, etConfirmPassword;
    private Button btnRegister;
    private TextView tvLoginLink;

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.frag_register, container, false);

        tilDisplayName = view.findViewById(R.id.tilDisplayName);
        tilEmail = view.findViewById(R.id.tilEmail);
        tilPassword = view.findViewById(R.id.tilPassword);
        tilConfirmPassword = view.findViewById(R.id.tilConfirmPassword);
        etDisplayName = view.findViewById(R.id.etDisplayName);
        etEmail = view.findViewById(R.id.etEmail);
        etPassword = view.findViewById(R.id.etPassword);
        etConfirmPassword = view.findViewById(R.id.etConfirmPassword);
        btnRegister = view.findViewById(R.id.btnRegister);
        tvLoginLink = view.findViewById(R.id.tvLoginLink);

        btnRegister.setOnClickListener(v -> handleRegister());

        tvLoginLink.setOnClickListener(v -> {
            Navigation.findNavController(v).navigate(R.id.navigation_login);
        });

        return view;
    }

    private void handleRegister() {
        String displayName = etDisplayName.getText().toString().trim();
        String email = etEmail.getText().toString().trim();
        String password = etPassword.getText().toString().trim();
        String confirmPassword = etConfirmPassword.getText().toString().trim();

        boolean hasError = false;

        if (TextUtils.isEmpty(displayName)) {
            tilDisplayName.setError("This field is required");
            hasError = true;
        } else {
            tilDisplayName.setError(null);
        }

        if (TextUtils.isEmpty(email)) {
            tilEmail.setError("This field is required");
            hasError = true;
        } else {
            tilEmail.setError(null);
        }

        if (TextUtils.isEmpty(password)) {
            tilPassword.setError("This field is required");
            hasError = true;
        } else {
            tilPassword.setError(null);
        }

        if (TextUtils.isEmpty(confirmPassword)) {
            tilConfirmPassword.setError("This field is required");
            hasError = true;
        } else {
            tilConfirmPassword.setError(null);
        }

        if (hasError) {
            return;
        }

        // Email format check only for register
        if (!Patterns.EMAIL_ADDRESS.matcher(email).matches()) {
            tilEmail.setError("Invalid email format (e.g. name@example.com)");
            etEmail.requestFocus();
            return;
        } else {
            tilEmail.setError(null);
        }

        // Password length check for register
        if (password.length() < 8) {
            tilPassword.setError("Password must be at least 8 characters");
            etPassword.requestFocus();
            return;
        } else {
            tilPassword.setError(null);
        }

        // Password matching check
        if (!password.equals(confirmPassword)) {
            tilConfirmPassword.setError("Passwords do not match");
            etConfirmPassword.requestFocus();
            return;
        } else {
            tilConfirmPassword.setError(null);
        }

        UserCreate userCreate = new UserCreate(email, displayName, password);
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);

        btnRegister.setEnabled(false);
        btnRegister.setText("Registering...");

        apiService.register(userCreate).enqueue(new Callback<UserPublic>() {
            @Override
            public void onResponse(Call<UserPublic> call, Response<UserPublic> response) {
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragRegister.this, response)) {
                    btnRegister.setEnabled(true);
                    btnRegister.setText("Register");
                    return;
                }
                if (response.isSuccessful() && response.body() != null) {
                    ApiErrorHelper.showToastSafe(FragRegister.this, "Registration successful! Logging in...");
                    // Auto-login after registration
                    UserLogin userLogin = new UserLogin(email, password);
                    apiService.login(userLogin).enqueue(new Callback<TokenResponse>() {
                        @Override
                        public void onResponse(Call<TokenResponse> loginCall, Response<TokenResponse> loginResponse) {
                            if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragRegister.this, loginResponse)) {
                                btnRegister.setEnabled(true);
                                btnRegister.setText("Register");
                                return;
                            }
                            if (loginResponse.isSuccessful() && loginResponse.body() != null) {
                                AuthManager.saveToken(getContext(), loginResponse.body().getAccessToken());
                                if (ApiErrorHelper.isFragmentAlive(FragRegister.this) && getView() != null) {
                                    NavOptions navOptions = new NavOptions.Builder()
                                            .setPopUpTo(R.id.nav_graph, true)
                                            .build();
                                    Navigation.findNavController(getView()).navigate(R.id.navigation_wardrobe, null, navOptions);
                                }
                            } else {
                                String loginError = ApiErrorHelper.parseErrorMessage(loginResponse, "Login failed");
                                ApiErrorHelper.runOnMainIfAlive(FragRegister.this, () -> {
                                    tilEmail.setError(loginError);
                                    etEmail.requestFocus();
                                    btnRegister.setEnabled(true);
                                    btnRegister.setText("Register");
                                });
                            }
                        }

                        @Override
                        public void onFailure(Call<TokenResponse> loginCall, Throwable t) {
                            ApiErrorHelper.runOnMainIfAlive(FragRegister.this, () -> {
                                ApiErrorHelper.showToastSafe(FragRegister.this, ApiErrorHelper.getNetworkErrorMessage(t));
                                btnRegister.setEnabled(true);
                                btnRegister.setText("Register");
                            });
                        }
                    });
                } else {
                    String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Registration failed");
                    ApiErrorHelper.runOnMainIfAlive(FragRegister.this, () -> {
                        tilEmail.setError(errorMsg);
                        etEmail.requestFocus();
                        btnRegister.setEnabled(true);
                        btnRegister.setText("Register");
                    });
                }
            }

            @Override
            public void onFailure(Call<UserPublic> call, Throwable t) {
                ApiErrorHelper.runOnMainIfAlive(FragRegister.this, () -> {
                    ApiErrorHelper.showToastSafe(FragRegister.this, ApiErrorHelper.getNetworkErrorMessage(t));
                    btnRegister.setEnabled(true);
                    btnRegister.setText("Register");
                });
            }
        });
    }
}
