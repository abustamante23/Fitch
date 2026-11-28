package com.example.fitch;

import android.os.Bundle;
import android.text.TextUtils;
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

public class FragLogin extends Fragment {

    private TextInputLayout tilEmail, tilPassword;
    private EditText etEmail, etPassword;
    private Button btnLogin;
    private TextView tvRegisterLink;

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.frag_login, container, false);

        tilEmail = view.findViewById(R.id.tilEmail);
        tilPassword = view.findViewById(R.id.tilPassword);
        etEmail = view.findViewById(R.id.etEmail);
        etPassword = view.findViewById(R.id.etPassword);
        btnLogin = view.findViewById(R.id.btnLogin);
        tvRegisterLink = view.findViewById(R.id.tvRegisterLink);

        btnLogin.setOnClickListener(v -> handleLogin());

        tvRegisterLink.setOnClickListener(v -> {
            Navigation.findNavController(v).navigate(R.id.navigation_register);
        });

        // Reset the static login redirect guard when this screen is created,
        // so rapid auth navigation doesn't get stuck behind a stale flag.
        ApiErrorHelper.resetLoginRedirectGuard();

        return view;
    }

    @Override
    public void onViewCreated(@NonNull View view, @Nullable Bundle savedInstanceState) {
        super.onViewCreated(view, savedInstanceState);
        // Check if already logged in once view is fully created and attached to NavController
        if (AuthManager.getToken(getContext()) != null) {
            try {
                NavOptions navOptions = new NavOptions.Builder()
                        .setPopUpTo(R.id.nav_graph, true)
                        .build();
                Navigation.findNavController(view).navigate(R.id.navigation_wardrobe, null, navOptions);
            } catch (Exception e) {
                e.printStackTrace();
            }
        }
    }

    private void handleLogin() {
        String email = etEmail.getText().toString().trim();
        String password = etPassword.getText().toString().trim();

        boolean hasError = false;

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

        if (hasError) {
            return;
        }

        UserLogin userLogin = new UserLogin(email, password);
        ApiService apiService = ApiClient.getClient(getContext()).create(ApiService.class);

        btnLogin.setEnabled(false);
        btnLogin.setText("Logging in...");

        apiService.login(userLogin).enqueue(new Callback<TokenResponse>() {
            @Override
            public void onResponse(Call<TokenResponse> call, Response<TokenResponse> response) {
                if (ApiErrorHelper.handleUnauthorizedIfNeeded(FragLogin.this, response)) {
                    btnLogin.setEnabled(true);
                    btnLogin.setText("Login");
                    return;
                }
                if (response.isSuccessful() && response.body() != null) {
                    String token = response.body().getAccessToken();
                    AuthManager.saveToken(getContext(), token);
                    ApiErrorHelper.showToastSafe(FragLogin.this, "Login successful!");
                    if (ApiErrorHelper.isFragmentAlive(FragLogin.this) && getView() != null) {
                        NavOptions navOptions = new NavOptions.Builder()
                                .setPopUpTo(R.id.nav_graph, true)
                                .build();
                        Navigation.findNavController(getView()).navigate(R.id.navigation_wardrobe, null, navOptions);
                    }
                } else {
                    String errorMsg = ApiErrorHelper.parseErrorMessage(response, "Invalid email or password");
                    ApiErrorHelper.runOnMainIfAlive(FragLogin.this, () -> {
                        if (tilPassword != null) tilPassword.setError(errorMsg);
                        if (etPassword != null) etPassword.requestFocus();
                    });
                }
                ApiErrorHelper.runOnMainIfAlive(FragLogin.this, () -> {
                    btnLogin.setEnabled(true);
                    btnLogin.setText("Login");
                });
            }

            @Override
            public void onFailure(Call<TokenResponse> call, Throwable t) {
                ApiErrorHelper.runOnMainIfAlive(FragLogin.this, () -> {
                    Toast.makeText(requireContext(), ApiErrorHelper.getNetworkErrorMessage(t), Toast.LENGTH_SHORT).show();
                    btnLogin.setEnabled(true);
                    btnLogin.setText("Login");
                });
            }
        });
    }
}
